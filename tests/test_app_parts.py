"""Preview, history, reports, OpenAI client and publishing (with stand-ins for the network)."""
import io
import json

import httpx2
import openpyxl
import pandas as pd
import pytest

import config
from agents.business_intelligence_agent import analyse
from dashboard.measures import apply_filters
from dashboard.preview import figure, kpi_html, selection_filters, table_frame
from dashboard.specification import ChartSpec
from powerbi.publisher import API, FabricClient, PublishError
from utils import project_store, reports
from utils.data_cleaner import PreparedData


def test_every_chart_type_draws(spec, sales):
    df, base = apply_filters(sales.df.head(500), [], spec.date_column)
    for kind in ("bar", "column", "line", "area", "pie", "donut", "stacked_bar", "stacked_column", "combo", "scatter", "gauge"):
        for dim in ("Region", "Order_Date"):
            two = ["Total Sales", "Total Profit"]
            c = ChartSpec(title=kind, chart_type=kind, dimension=None if kind == "gauge" else dim, date_grain="quarter" if dim == "Order_Date" else None,
                          measures=two if kind in ("combo", "scatter") else two[:1], series="Segment" if "stacked" in kind else None)
            assert len(figure(c, spec, df, base).data) >= 1
    m = ChartSpec(title="m", chart_type="matrix", dimension="Region", series="Segment", measures=["Total Sales"])
    assert "Consumer" in table_frame(m, spec, df, base).columns


def test_slicers_filter_the_preview(spec, sales):
    year = spec.slicers[0]
    df, _ = apply_filters(sales.df, selection_filters(spec, {year.id: ["2024"]}), spec.date_column)
    assert set(df["Order_Date"].dt.year) == {2024}
    assert figure(spec.charts[0], spec, df.head(0), df.head(0)) is None


def test_titles_are_escaped(spec, sales):
    spec.measures[0].name = "<script>x</script>"
    assert "<script>" not in kpi_html(spec, ["<script>x</script>"], sales.df, sales.df)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "EXPORTS_DIR", tmp_path / "exports")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-test")
    from agents.data_profiler import suggest_columns
    name = "HR_Employees.csv"
    data = (config.SAMPLES_DIR / name).read_bytes()
    src = project_store.Source(file_name=name)
    raw = project_store.load_raw(src, data)
    src.columns = suggest_columns(raw).to_dict("records")
    return src, data, tmp_path


def test_history(store, hr):
    from tests.conftest import auto
    src, data, tmp = store
    spec = auto(hr)
    pid = project_store.create(spec, src, data, len(hr.df))
    project_store.mark_exported(pid)
    spec.title = "New name"
    project_store.save(pid, spec, "Renamed")
    project_store.save(pid, spec, "Same again")
    p = project_store.load(pid)
    assert p.meta.name == "New name" and p.meta.export_status == "Changed since export" and len(p.versions) == 2
    pd.testing.assert_frame_equal(p.data.df, hr.df)
    assert project_store.source_bytes(pid) == data
    for f in (tmp / "projects").rglob("*.json"):
        assert "sk-secret-test" not in f.read_text("utf-8")
    assert [m.id for m in project_store.list_projects()] == [pid]
    project_store.delete(pid)
    assert not project_store.list_projects()


def test_project_ids_cannot_leave_the_folder():
    for bad in ("../../etc", "a/b", "", "C:\\x"):
        with pytest.raises(project_store.ProjectError):
            project_store.load(bad)


def test_reports(spec, sales):
    small = PreparedData(sales.df.head(50).assign(Product="=1+1"), sales.types, sales.profile, sales.log)
    wb = openpyxl.load_workbook(io.BytesIO(reports.prepared_excel(small)))
    ws = wb["Prepared data"]
    col = [c.value for c in ws[1]].index("Product") + 1
    assert ws.max_row == 51 and ws.cell(2, col).data_type == "s"
    assert b"Blank values" in reports.quality_report(sales)
    text = reports.analysis_summary(spec, sales, analyse(sales.profile, None)[0], []).decode()
    assert "Technology is highest" in text and "DIVIDE" in text


def _openai(handler):
    from openai import OpenAI

    from utils.llm_client import LLMClient

    def respond(r):
        code, headers, body = handler(r)
        return httpx2.Response(code, headers=headers, content=body)
    http = httpx2.Client(transport=httpx2.MockTransport(respond))
    return LLMClient("sk-secret-test", "test-model", OpenAI(api_key="sk-secret-test", http_client=http, max_retries=0))


def test_openai_errors_are_friendly_and_hide_the_key():
    from agents.drafts import EditPlan
    from utils.llm_client import LLMError
    for code in (401, 404, 429, 500):
        with pytest.raises(LLMError) as e:
            _openai(lambda r, code=code: (code, {}, b'{"error":{"message":"sk-secret-test"}}')).parse("i", "x", EditPlan)
        assert "sk-secret" not in str(e.value)


def test_openai_request_and_answer():
    from agents.drafts import EditPlan
    seen = {}

    def answer(r):
        seen.update(json.loads(r.content))
        text = json.dumps({"operations": [], "reply": "ok", "problems": [], "questions": []})
        body = {"id": "r", "object": "response", "created_at": 0, "model": "test-model", "status": "completed", "parallel_tool_calls": True, "tool_choice": "auto",
                "tools": [], "output": [{"type": "message", "id": "m", "role": "assistant", "status": "completed",
                                         "content": [{"type": "output_text", "text": text, "annotations": []}]}]}
        return 200, {"content-type": "application/json"}, json.dumps(body).encode()
    assert _openai(answer).parse("i", "x", EditPlan).reply == "ok"
    assert seen["store"] is False and seen["text"]["format"]["strict"] is True


class _Reply:
    def __init__(self, code, body=None, headers=None):
        self.status_code, self._b, self.headers = code, body, headers or {}

    def json(self):
        return self._b


class _Session:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.replies.pop(0)


def test_publish(spec, sales, tmp_path):
    from powerbi.exporter import export_project
    r = export_project(spec, sales.df.head(50), sales.types, sales.profile.table_name, tmp_path / "x")
    s = _Session(_Reply(202, headers={"x-ms-operation-id": "op", "Retry-After": "1"}), _Reply(200, {"status": "Running"}), _Reply(200, {"status": "Succeeded"}),
                 _Reply(200, {"id": "model-1"}), _Reply(201, {"id": "report-1"}))
    url = FabricClient("tok", s, sleep=lambda _: None).publish(r.folder, r.pbip.stem, "ws")
    assert url.endswith("/ws/reports/report-1") and all(u.startswith(API) for _, u, _ in s.calls)
    import base64
    parts = {p["path"]: base64.b64decode(p["payload"]) for p in s.calls[-1][2]["json"]["definition"]["parts"]}
    assert b"semanticmodelid=model-1" in parts["definition.pbir"] and "definition/report.json" in parts


def test_publish_problems():
    for code in (401, 403, 500):
        with pytest.raises(PublishError):
            FabricClient("tok", _Session(_Reply(code, {}))).workspaces()
    s = _Session(_Reply(200, {"value": [{"id": "1", "displayName": "Team", "type": "Workspace"}]}))
    assert FabricClient("tok", s).workspaces() == [{"id": "1", "name": "Team"}]
    assert s.calls[0][2]["params"] == {"roles": "Admin,Member,Contributor"}
