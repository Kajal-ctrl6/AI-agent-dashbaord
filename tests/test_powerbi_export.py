import io
import json
import zipfile

import pandas as pd
import pytest

from agents.refinement_agent import refine
from agents.validation_agent import types_of
from dashboard.specification import THEMES, ChartSpec
from powerbi.exporter import ExportError, companion_files, export_project, zip_project
from powerbi.theme_generator import custom_theme
from tests.conftest import auto, frame, plan


def export(spec, data, target, **kw):
    return export_project(spec, data.df, types_of(data.profile), data.profile.table_name, target, **kw)


def visuals(folder):
    return [json.loads(p.read_text("utf-8")) for p in folder.rglob("visual.json")]


def test_project_is_complete_and_valid(spec, sales, tmp_path):
    r = export(spec, sales, tmp_path / "out")
    assert r.validation["ok"] and r.pbip.exists()
    v = visuals(r.folder)
    types = [x["visual"]["visualType"] for x in v]
    assert types.count("cardVisual") == 5 and types.count("slicer") == 3 and "donutChart" in types and "tableEx" in types
    model = next(r.folder.rglob("relationships.tmdl")).read_text("utf-8")
    assert "Calendar" in model
    for f in r.folder.rglob("*.tmdl"):
        raw = f.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw


@pytest.mark.parametrize("change", ["move slicers to the left", "make kpi cards compact", "use a light theme", "only show North",
                                    "add sales vs profit scatter", "add sales by region and segment", "add profit margin gauge", "add quarterly sales trend by region"])
def test_variants_export(spec, sales, tmp_path, change):
    r = refine(change, spec, sales.profile)
    assert r.changes
    small = sales.df.head(400)
    assert export_project(r.spec, small, sales.types, sales.profile.table_name, tmp_path / "x").validation["ok"]


def test_every_chart_type_exports(spec, sales, tmp_path):
    for kind in ("bar", "column", "line", "area", "pie", "donut", "matrix", "table", "stacked_bar", "stacked_column", "combo", "scatter", "gauge"):
        two = ["Total Sales", "Total Profit"]
        spec.charts.append(ChartSpec(title=kind, chart_type=kind, dimension=None if kind == "gauge" else "Region",
                                     measures=two if kind in ("combo", "scatter") else two[:1], series="Segment" if "stacked" in kind else None))
    assert export_project(spec, sales.df.head(300), sales.types, sales.profile.table_name, tmp_path / "x").validation["ok"]


def test_other_datasets_and_modes(hr, inventory, tmp_path):
    for i, d in enumerate((hr, inventory)):
        assert export(auto(d), d, tmp_path / str(i)).validation["ok"]
        r = export(auto(d), d, tmp_path / f"l{i}", data_mode="linked")
        assert r.validation["ok"] and len(pd.read_csv(r.linked_csv)) == len(d.df)


def test_awkward_names_and_values(tmp_path):
    raw = pd.DataFrame({"Sales [€] \"x\"": [1.5, 2, 3], "Kunde's Ort": ["Zürich", "a\"b", "=1+1"], "日付": ["2024-01-01", "2024-02-01", "2024-03-01"]})
    d = frame(raw, "O'Brien, 2024.xlsx")
    assert export(auto(d), d, tmp_path / "x").validation["ok"]


def test_nothing_is_overwritten_without_consent(spec, sales, tmp_path):
    t = tmp_path / "out"
    export(spec, sales, t)
    (t / "mine.txt").write_text("keep")
    with pytest.raises(ExportError):
        export(spec, sales, t)
    assert (t / "mine.txt").exists()
    export(spec, sales, t, overwrite=True)


def test_bad_measure_stops_the_export(spec, sales, tmp_path):
    spec.measures[0].kind, spec.measures[0].custom_dax = "custom", "SUM('Sales Data'[Nope])"
    with pytest.raises(ExportError):
        export(spec, sales, tmp_path / "x")
    assert not (tmp_path / "x").exists()


def test_zip_and_companions(spec, sales, tmp_path):
    r = export(spec, sales, tmp_path / "out")
    extra = companion_files(spec, sales.profile.table_name, sales.types)
    names = zipfile.ZipFile(io.BytesIO(zip_project(r, extra))).namelist()
    assert any(n.endswith(".pbip") for n in names) and any("HOW TO OPEN" in n for n in names) and any(n.endswith(".dax") for n in names)


def test_themes_validate(spec, sales, tmp_path):
    for i, t in enumerate([*THEMES.values(), custom_theme("#FF8800"), custom_theme("#3366CC", "#FFFFFF")]):
        spec.theme = t
        assert export_project(spec, sales.df.head(50), sales.types, sales.profile.table_name, tmp_path / str(i)).validation["ok"]


def test_empty_plan_is_refused(spec, sales, tmp_path):
    empty, _ = plan("x", sales)
    empty.measures, empty.charts = [], []
    with pytest.raises(ExportError):
        export(empty, sales, tmp_path / "x")
