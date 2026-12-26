"""Pieces used on several screens."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.layout_engine import build_layout
from dashboard.measures import apply_filters
from dashboard.preview import figure, kpi_html, selection_filters, slicer_options, table_frame, title_html
from dashboard.specification import DashboardSpec, FilterSpec, Issue
from utils.data_cleaner import PreparedData

PLOTLY = {"displayModeBar": False}
OPERATORS = {"in": "is any of", "not_in": "is none of", "gte": "is at least", "lte": "is at most", "between": "is between"}


def date_columns(df: pd.DataFrame) -> dict:
    """Show dates without a time of day."""
    return {c: st.column_config.DateColumn(format="YYYY-MM-DD") for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])}


def show_issues(issues: list[Issue]) -> None:
    for i in issues:
        if i.level == "question":
            continue
        text = i.message + (f"  \n{i.suggestion}" if i.suggestion else "")
        {"error": st.error, "warning": st.warning}.get(i.level, st.info)(text.replace("$", "\\$"))


def questions(issues: list[Issue], key: str) -> dict[str, str]:
    """Ask about unclear words. Returns the answers once the button is pressed."""
    asked = [i for i in issues if i.level == "question"]
    if not asked:
        return {}
    with st.container(border=True, key=f"card-q-{key}"):
        st.markdown("**A quick question before you continue**")
        picks = {}
        for n, i in enumerate(asked):
            if i.options and i.phrase:
                v = st.selectbox(i.message, i.options, index=None, placeholder="Choose a column", key=f"q-{key}-{n}")
                if v:
                    picks[i.phrase] = v
            else:
                st.write(i.message)
                if i.suggestion:
                    st.caption(i.suggestion)
        if any(i.options for i in asked) and st.button("Use these answers", type="primary", key=f"qb-{key}", disabled=not picks):
            return picks
    return {}


def filter_editor(data: PreparedData, spec: DashboardSpec, key: str) -> FilterSpec | None:
    """Inputs for one filter. Returns it when 'Add filter' is pressed and it is complete."""
    a, b, c = st.columns([2, 1.4, 3], vertical_alignment="bottom")
    col = a.selectbox("Column", list(data.types), key=f"{key}-c")
    dtype = data.types[col]
    part = None
    if col == spec.date_column:
        part = b.selectbox("Use", ["year", "month", "quarter", "date"], key=f"{key}-p")
    ranged = part == "date" or part is None and dtype in ("integer", "decimal", "date")
    ops = ["between", "gte", "lte"] if ranged else ["in", "not_in"]
    op = (c if part else b).selectbox("Rule", ops, format_func=OPERATORS.get, key=f"{key}-o-{ranged}")
    s = data.df[col]
    values: list[str] = []
    if not ranged:
        from dashboard.specification import SlicerSpec
        values = st.multiselect("Values", slicer_options(SlicerSpec(column=col, date_part=part), data.df)[:2000], key=f"{key}-v-{col}-{part}")
    elif s.notna().any():
        x, y = st.columns(2)
        if dtype == "date":
            lo, hi = s.min().date(), s.max().date()
            first = x.date_input("From" if op != "lte" else "Up to", lo if op != "lte" else hi, min_value=lo, max_value=hi, key=f"{key}-d1-{col}-{op}")
            values = [str(first)]
            if op == "between":
                values.append(str(y.date_input("To", hi, min_value=lo, max_value=hi, key=f"{key}-d2-{col}")))
        else:
            lo, hi = float(s.min()), float(s.max())
            values = [f"{x.number_input('From' if op != 'lte' else 'Up to', value=lo if op != 'lte' else hi, key=f'{key}-n1-{col}-{op}'):g}"]
            if op == "between":
                values.append(f"{y.number_input('To', value=hi, key=f'{key}-n2-{col}'):g}")
    if st.button("Add filter", icon=":material/filter_alt:", key=f"{key}-add", disabled=not values):
        return FilterSpec(column=col, date_part=part, operator=op, values=values)
    return None


def filter_text(f: FilterSpec) -> str:
    return f"{f.column}{f' ({f.date_part})' if f.date_part else ''} {OPERATORS[f.operator]} {' and '.join(f.values) if f.operator == 'between' else ', '.join(f.values)}"


def _slicer(s, df: pd.DataFrame, key: str) -> list:
    if s.mode == "range":
        v = df[s.column].dropna()
        if v.empty or v.min() == v.max():
            st.caption(f"{s.label}: only one value")
            return []
        if pd.api.types.is_datetime64_any_dtype(v):
            lo, hi = v.min().date(), v.max().date()
            d = [pd.Timestamp(x).date() for x in s.default_values] if len(s.default_values) == 2 else [lo, hi]
            got = st.date_input(s.label, (max(lo, d[0]), min(hi, d[1])), min_value=lo, max_value=hi, key=key)
            return [str(x) for x in got] if len(got) == 2 and tuple(got) != (lo, hi) else []
        lo, hi = float(v.min()), float(v.max())
        d = [float(x) for x in s.default_values] if len(s.default_values) == 2 else [lo, hi]
        got = st.slider(s.label, lo, hi, (max(lo, d[0]), min(hi, d[1])), key=key)
        return list(got) if got != (lo, hi) else []
    options = slicer_options(s, df)
    default = [x for x in s.default_values if x in options]
    if s.mode == "single":
        got = st.selectbox(s.label, options, index=options.index(default[0]) if default else None, placeholder="All", key=key)
        return [got] if got is not None else []
    return st.multiselect(s.label, options, default=default, placeholder="All", key=key)


def render_preview(spec: DashboardSpec, data: PreparedData, rev: int) -> None:
    """The dashboard, with working slicers, in the order and proportions of the Power BI page."""
    st.html(f"<style>.st-key-preview {{background:{spec.theme.background}; border:1px solid {spec.theme.border}; border-radius:16px; padding:1.2rem;}}"
            f".st-key-preview label p, .st-key-preview [data-testid='stMarkdown'] p {{color:{spec.theme.text};}}"
            ".st-key-preview [data-testid='stPlotlyChart'] {border-radius:12px; overflow:hidden; border:1px solid " + spec.theme.border + ";}</style>")
    page = build_layout(spec)
    with st.container(key="preview"):
        st.html(title_html(spec))
        chosen: dict[str, list] = {}
        body = st.container()
        if spec.slicers and spec.layout.slicer_position == "left":
            side, body = st.columns([1, 5])
            with side:
                for s in spec.slicers:
                    chosen[s.id] = _slicer(s, data.df, f"pv-{s.id}-{rev}")
        elif spec.slicers:
            with body:
                for start in range(0, len(spec.slicers), 6):
                    row = spec.slicers[start:start + 6]
                    for c, s in zip(st.columns(len(row)), row):
                        with c:
                            chosen[s.id] = _slicer(s, data.df, f"pv-{s.id}-{rev}")
        with body:
            df, base = apply_filters(data.df, spec.filters + selection_filters(spec, chosen), spec.date_column)
            if spec.filters:
                st.caption("Page filter: " + "; ".join(filter_text(f) for f in spec.filters))
            if df.empty:
                st.info("No rows match these choices. Change a slicer or filter.")
                return
            for row in page.kpi_rows:
                st.html(kpi_html(spec, row, df, base))
            sizes = {b.ref: b for b in page.of("chart")}
            for row in page.chart_rows:
                for c, cid in zip(st.columns([sizes[i].w for i in row]), row):
                    ch = spec.chart(cid)
                    with c:
                        if ch.chart_type in ("table", "matrix"):
                            st.markdown(f"**{ch.title}**")
                            rows = table_frame(ch, spec, df, base)
                            st.dataframe(rows, hide_index=True, height=260, column_config=date_columns(rows), key=f"tb-{cid}-{rev}")
                        else:
                            fig = figure(ch, spec, df, base, int(sizes[cid].h))
                            if fig is None:
                                st.info(f"{ch.title}: no data for these choices.")
                            else:
                                st.plotly_chart(fig, theme=None, config=PLOTLY, key=f"ch-{cid}-{rev}")
        if any(m.kind == "custom" for m in spec.kpis):
            st.caption("KPIs with hand-written DAX show “–” here. Power BI calculates them.")
