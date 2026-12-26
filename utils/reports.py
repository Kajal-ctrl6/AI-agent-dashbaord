"""Files the user can download next to the Power BI project."""
from __future__ import annotations

import html
import io

import pandas as pd
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from agents.data_profiler import DatasetProfile, quality_issues
from agents.drafts import DatasetInsight
from dashboard.measures import apply_filters, chart_data, evaluate, format_value
from dashboard.specification import CHART_LABELS, DashboardSpec, Issue
from powerbi.dax_generator import explain, generate_dax
from utils.data_cleaner import PreparedData
from utils.helpers import now_text

_CSS = ("body{font:15px/1.55 'Segoe UI',system-ui,sans-serif;color:#14201b;max-width:980px;margin:32px auto;padding:0 20px}"
        "h1{color:#00875a;margin-bottom:4px}h2{margin-top:32px;border-bottom:2px solid #d5e2db;padding-bottom:4px}"
        "table{border-collapse:collapse;width:100%;font-size:14px}th{background:#00875a;color:#fff;text-align:left}"
        "th,td{padding:6px 10px;border:1px solid #d5e2db;vertical-align:top}pre{background:#f3f7f5;padding:10px;white-space:pre-wrap}"
        ".s{color:#5a6762}.high{color:#b3261e;font-weight:600}.medium{color:#9a5b00;font-weight:600}")


def _page(title: str, body: str) -> bytes:
    return (f"<!doctype html><html lang='en'><meta charset='utf-8'><title>{html.escape(title)}</title><style>{_CSS}</style>"
            f"<h1>{html.escape(title)}</h1><p class='s'>Created {now_text()} by BI Agent</p>{body}</html>").encode("utf-8")


def _table(head: list[str], rows: list[list]) -> str:
    if not rows:
        return "<p>None.</p>"
    th = "".join(f"<th>{html.escape(h)}</th>" for h in head)
    return f"<table><tr>{th}</tr>" + "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in r) + "</tr>" for r in rows) + "</table>"


def prepared_excel(data: PreparedData) -> bytes:
    """The data Power BI loads, a column guide and the list of changes."""
    buf, p = io.BytesIO(), data.profile
    df = data.df.copy()
    for c, t in data.types.items():
        if t in ("text", "category"):  # text starting with '=' stays text, it never becomes a formula
            df[c] = df[c].astype(object)
    guide = pd.DataFrame([{"Column": c.name, "Original name": c.original_name, "Type": c.dtype, "Blank": c.missing,
                           "Distinct values": c.unique, "Not readable": c.unparsed} for c in p.columns])
    log = pd.DataFrame({"What was done": data.log or ["Nothing had to be changed."]})
    with pd.ExcelWriter(buf, engine="openpyxl", datetime_format="yyyy-mm-dd") as w:
        for name, frame in (("Prepared data", df), ("Columns", guide), ("Changes", log)):
            frame.to_excel(w, sheet_name=name, index=False)
            ws = w.sheets[name]
            ws.freeze_panes = "A2"
            for i, col in enumerate(frame.columns, 1):
                cell = ws.cell(1, i)
                cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="00875A")
                longest = max([len(str(col)), *(len(str(v)) for v in frame[col].head(200))])
                ws.column_dimensions[get_column_letter(i)].width = min(60, longest + 3)
        for row in w.sheets["Prepared data"].iter_rows(min_row=2):
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    return buf.getvalue()


def quality_report(data: PreparedData) -> bytes:
    p = data.profile
    issues = quality_issues(p, data.df)
    cells = max(1, p.n_rows * p.n_cols)
    body = ("<h2>Overview</h2>" + _table(["Rows", "Columns", "Exact duplicate rows", "Blank cells", "Filled cells"],
                                         [[f"{p.n_rows:,}", p.n_cols, p.duplicate_rows, f"{p.missing_cells:,}", f"{1 - p.missing_cells / cells:.1%}"]])
            + "<h2>Findings</h2>" + _table(["Severity", "Column", "Finding", "Count", "Advice"],
                                           [[i["severity"], i["column"], i["issue"], f"{i['count']:,}", i["advice"]] for i in issues])
            + "<h2>Columns</h2>" + _table(["Column", "Name in file", "Type", "Blank", "Distinct", "Range"],
                                          [[c.name, c.original_name, c.dtype, f"{c.missing:,}", f"{c.unique:,}", _range(c)] for c in p.columns])
            + "<h2>What was changed in the prepared data</h2><ul>"
            + "".join(f"<li>{html.escape(x)}</li>" for x in (data.log or ["Nothing had to be changed."])) + "</ul>"
            + "<p class='s'>The uploaded file itself was not changed.</p>")
    return _page(f"Data quality report: {p.dataset_name}", body)


def _range(c) -> str:
    if c.date_min:
        return f"{c.date_min} to {c.date_max}"
    if c.minimum is not None:
        return f"{c.minimum:,.2f} to {c.maximum:,.2f}"
    return ""


def facts(spec: DashboardSpec, df: pd.DataFrame, base: pd.DataFrame) -> list[str]:
    """One computed sentence per chart. Nothing here comes from the AI."""
    out = []
    for c in spec.charts:
        if c.columns or not c.dimension or not c.measures or c.series:
            continue
        m = spec.measure(c.measures[0])
        d = chart_data(c, spec, df, base).dropna(subset=[m.name])
        if len(d) < 2:
            continue

        def f(v: float) -> str:
            return format_value(v, m, spec.currency_symbol)

        hi, lo = d.loc[d[m.name].astype(float).idxmax()], d.loc[d[m.name].astype(float).idxmin()]
        if c.dimension == spec.date_column:
            def name(v: object) -> str:
                return v.strftime("%d %B %Y" if c.date_grain == "day" else "%B %Y") if isinstance(v, pd.Timestamp) else str(v)
            out.append(f"{c.title}: highest in {name(hi[c.dimension])} ({f(hi[m.name])}), lowest in {name(lo[c.dimension])} ({f(lo[m.name])}).")
        else:
            text = f"{c.title}: {hi[c.dimension]} is highest with {f(hi[m.name])}"
            if m.kind in ("aggregate", "sum_product", "row_count") and m.aggregation in (None, "SUM", "COUNT") and not c.top_n and (d[m.name] >= 0).all():
                text += f" ({hi[m.name] / d[m.name].sum():.0%} of the total)"
            out.append(text + ("." if c.top_n else f"; {lo[c.dimension]} is lowest with {f(lo[m.name])}."))
    return out


def analysis_summary(spec: DashboardSpec, data: PreparedData, insight: DatasetInsight | None, issues: list[Issue]) -> bytes:
    p = data.profile
    df, base = apply_filters(data.df, spec.filters, spec.date_column)
    kpis = [[m.name, format_value(evaluate(m, spec, df, base), m, spec.currency_symbol, short=False),
             m.explanation or explain(m, spec, p.table_name)] for m in spec.kpis]
    body = f"<h2>About the data</h2><p>{html.escape(insight.summary) if insight else ''}</p>"
    if insight and insight.columns:
        body += _table(["Column", "Role", "Meaning"], [[c.column, c.role, c.meaning] for c in insight.columns])
    body += "<h2>Key figures</h2>" + _table(["KPI", "Value", "How it is calculated"], kpis)
    body += "<h2>What the charts show</h2><ul>" + "".join(f"<li>{html.escape(x)}</li>" for x in facts(spec, df, base)) + "</ul>"
    body += "<h2>Why these charts</h2>" + _table(["Chart", "Type", "Reason"], [[c.title, CHART_LABELS[c.chart_type], c.reason] for c in spec.charts])
    body += "<h2>DAX measures</h2>" + "".join(
        f"<p><b>{html.escape(m.name)}</b></p><pre>{html.escape(generate_dax(m, spec, p.table_name, data.types))}</pre>" for m in spec.measures)
    if issues:
        body += "<h2>Assumptions and requests that could not be met</h2><ul>" + "".join(
            f"<li>{html.escape(i.message)} {html.escape(i.suggestion)}</li>" for i in issues) + "</ul>"
    return _page(f"Analysis summary: {spec.title}", body)
