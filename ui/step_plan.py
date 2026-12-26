"""Step 3: the plan, fully editable before anything is generated."""
from __future__ import annotations

import streamlit as st

from agents.chart_recommendation_agent import parse_chart, suitable_types
from agents.dax_agent import parse_kpi
from agents.drafts import DraftSlicer
from agents.refinement_agent import apply_operations, book_of, rename_measure, type_problem
from agents.drafts import edit
from agents.validation_agent import drop_unused_helpers, make_slicer, spec_problems, sync_detail_table, types_of
from dashboard.layout_engine import STYLES
from dashboard.preview import slicer_options
from dashboard.specification import (CHART_LABELS, GRAIN_LABELS, TEMPLATE_LABELS, THEMES, ChartSpec, Issue, SlicerSpec)
from powerbi.dax_generator import explain, generate_dax
from powerbi.theme_generator import custom_theme
from powerbi.validator import validate_dax
from ui import state
from ui.common import filter_editor, filter_text, show_issues
from ui.step_describe import ask_again
from ui.styles import swatches

FORMATS = {"number": "Number", "integer": "Whole number", "currency": "Currency", "percent": "Percent"}
SORTS = {"value_desc": "Highest first", "value_asc": "Lowest first", "category": "By name"}


def render() -> None:
    s = st.session_state
    if s.spec is None:
        state.go(1 if s.data else 0)
        st.rerun()
    spec, p = s.spec, s.data.profile
    st.subheader("Check the plan")
    st.caption(f"Plan by: {s.plan_source or 'saved project'}. Nothing is generated yet. Change anything you like.")
    ask_again("plan")
    if s.issues:
        n = sum(i.level in ("warning", "error") for i in s.issues)
        with st.expander(f"Notes about your request ({n} could not be done as asked)" if n else "Notes and assumptions", expanded=n > 0):
            show_issues(s.issues)
    a, b = st.columns(2)
    spec.title = a.text_input("Title", spec.title, max_chars=80, key=f"t-{s.rev}").strip() or "Dashboard"
    spec.subtitle = b.text_input("Subtitle", spec.subtitle, max_chars=120, key=f"st-{s.rev}").strip()

    tabs = st.tabs([f"KPIs ({len(spec.kpis)})", f"Charts ({len(spec.charts)})", f"Slicers and filters ({len(spec.slicers) + len(spec.filters)})",
                    "Layout and theme", "Specification"])
    with tabs[0]:
        _kpis()
    with tabs[1]:
        _charts()
    with tabs[2]:
        _slicers()
    with tabs[3]:
        _look()
    with tabs[4]:
        st.caption("The checked, structured plan. The preview and the Power BI project are both built from it.")
        st.json(spec.model_dump(exclude={"theme": {"palette"}}), expanded=1)

    problems = spec_problems(s.spec, p)
    for x in problems:
        st.error(x)
    a, b, c, _ = st.columns([1.2, 1.5, 1, 3])
    if a.button("Back", icon=":material/arrow_back:", width="stretch"):
        state.go(1)
        st.rerun()
    if b.button("Preview dashboard", type="primary", icon=":material/visibility:", width="stretch", disabled=bool(problems) or not (spec.kpis or spec.charts)):
        state.save("Plan edited")
        state.go(3)
        st.rerun()
    if c.button("Undo", disabled=not s.past, width="stretch"):
        state.undo()
        st.rerun()


def _apply(ops, note: str) -> None:
    s = st.session_state
    r = apply_operations(ops, s.spec, s.data.profile)
    if r.changes:
        state.replace_spec(r.spec, note)
    s.flash = r.issues
    st.rerun()


def _flash(key: str) -> None:
    if msgs := st.session_state.pop("flash", None):
        show_issues(msgs)
        for i in msgs:
            if i.level == "question":
                st.warning(i.message + (f" Options: {', '.join(i.options)}." if i.options else ""))


def _problem(r) -> list[Issue]:
    out = [Issue(level="info", message=n) for n in r.notes]
    if r.question:
        out.append(Issue(level="warning", message=f"'{r.phrase}' could mean more than one column. Use one of these names: {', '.join(r.question.options)}."))
    elif r.problem:
        out.append(Issue(level="warning", message=r.problem, suggestion=r.suggestion))
    return out


def _kpis() -> None:
    s = st.session_state
    spec, p, rev = s.spec, s.data.profile, s.rev
    _flash("kpi")
    with st.form("add-kpi", clear_on_submit=True, border=False):
        a, b = st.columns([5, 1], vertical_alignment="bottom")
        text = a.text_input("Add a KPI in your own words", placeholder="average discount, number of customers, year over year sales growth …")
        if b.form_submit_button("Add KPI", icon=":material/add:", width="stretch") and text.strip():
            book = book_of(spec, p)
            known = {m.name for m in book.items}
            r = parse_kpi(text, book)
            if r.name:
                ops = [edit("add_kpi", kpi=m) for m in book.items if m.name not in known or m.name == r.name]
                shown = spec.measure(r.name)
                if shown and shown.show_card:
                    st.info(f"'{r.name}' is already in the plan.")
                else:
                    _apply(ops, f"Added KPI {r.name}")
            show_issues(_problem(r))
    if not spec.measures:
        st.info("No KPIs yet. Add one above.")
    types = types_of(p)
    for m in list(spec.measures):
        with st.expander(f"{m.name}" + ("" if m.show_card else "  ·  helper, no card"), icon=":material/monitoring:"):
            a, b, c, d = st.columns([3, 1.6, 1.3, 1], vertical_alignment="bottom")
            name = a.text_input("Name", m.name, key=f"kn-{m.name}-{rev}")
            fmt = b.selectbox("Format", list(FORMATS), list(FORMATS).index(m.format), format_func=FORMATS.get, key=f"kf-{m.name}-{rev}")
            m.format = fmt
            show = c.toggle("Show card", m.show_card, key=f"ks-{m.name}-{rev}")
            if show != m.show_card:
                m.show_card = show
                state.touch()
                st.rerun()
            if d.button("Remove", key=f"kr-{m.name}-{rev}", icon=":material/delete:"):
                _remove_measure(m.name)
            if name.strip() and name.strip() != m.name:
                state.remember()
                if err := rename_measure(spec, m.name, name, p):
                    s.past.pop()
                    st.warning(err)
                else:
                    state.touch()
                    st.rerun()
            st.caption(m.explanation or explain(m, spec, p.table_name))
            dax = generate_dax(m, spec, p.table_name, types)
            st.code(dax, language="dax")
            if st.toggle("Edit this DAX", key=f"ke-{m.name}-{rev}"):
                new = st.text_area("DAX", dax, height=140, key=f"kd-{m.name}-{rev}", label_visibility="collapsed")
                if st.button("Check and use", key=f"ka-{m.name}-{rev}", disabled=new.strip() == dax.strip()):
                    others = [x.name for x in spec.measures if x is not m]
                    if bad := validate_dax(new, p.table_name, types, others, bool(spec.date_column), m.name):
                        st.error("This DAX was not used.  \n" + "  \n".join(bad))
                    else:
                        state.remember()
                        for f in ("aggregation", "column", "column2", "filter_column", "filter_value", "measure_a", "measure_b"):
                            setattr(m, f, None)
                        m.kind, m.custom_dax, m.explanation = "custom", new.strip(), "Uses your own DAX."
                        state.save(f"Own DAX for {m.name}")
                        state.touch()
                        st.rerun()


def _remove_measure(name: str) -> None:
    s = st.session_state
    used = [c.title for c in s.spec.charts if name in c.measures]
    parents = [x.name for x in s.spec.measures if name in (x.measure_a, x.measure_b) or x.custom_dax and f"[{name}]" in x.custom_dax]
    state.remember()
    m = s.spec.measure(name)
    m.show_card = False
    drop_unused_helpers(s.spec)
    if s.spec.measure(name):
        s.flash = [Issue(level="info", message=f"The card '{name}' is gone. The measure stays, because it is used by {', '.join(used + parents)}.")]
    state.save(f"Removed KPI {name}")
    state.touch()
    st.rerun()


def _charts() -> None:
    s = st.session_state
    spec, p, rev = s.spec, s.data.profile, s.rev
    with st.form("add-chart", clear_on_submit=True, border=False):
        a, b = st.columns([5, 1], vertical_alignment="bottom")
        text = a.text_input("Add a chart in your own words", placeholder="monthly profit trend, sales by segment as a donut chart, top 5 customers …")
        if b.form_submit_button("Add chart", icon=":material/add:", width="stretch") and text.strip():
            book = book_of(spec, p)
            known = {m.name for m in book.items}
            c, r = parse_chart(text, book, spec.date_column)
            if c:
                ops = [edit("add_kpi", kpi=m) for m in book.items if m.name not in known]
                ops.append(edit("set_layout", detail_table=True) if c.chart_type == "table" and c.columns else edit("add_chart", chart=c))
                _apply(ops, f"Added chart {c.title}")
            show_issues(_problem(r))
    names = [m.name for m in spec.measures]
    dims = [c.name for c in p.columns if c.semantic != "id" or c.dtype == "category"]
    for i, c in enumerate(list(spec.charts)):
        with st.expander(f"{c.title}  ·  {CHART_LABELS[c.chart_type]}", icon=":material/bar_chart:"):
            _chart_editor(c, i, names, dims, rev)


def _chart_editor(c: ChartSpec, i: int, names: list[str], dims: list[str], rev: int) -> None:
    s = st.session_state
    spec, p, k = s.spec, s.data.profile, f"{c.id}-{rev}"
    a, b, d = st.columns([3, 2, 1.4], vertical_alignment="bottom")
    c.title = a.text_input("Title", c.title, max_chars=90, key=f"ct-{k}").strip() or c.title
    if c.columns:
        cols = st.multiselect("Columns", list(s.data.types), c.columns, key=f"cc-{k}")
        if cols:
            c.columns = spec.layout.detail_columns = cols
    else:
        good = suitable_types(c.dimension, p, spec.date_column)
        options = list(dict.fromkeys([c.chart_type, *good, *CHART_LABELS]))
        options = [o for o in options if o != "kpi"]
        kind = b.selectbox("Chart type", options, format_func=lambda t: CHART_LABELS[t] + ("  ✓" if t in good else ""), key=f"cy-{k}",
                           help="✓ marks types that suit this data.")
        if kind != c.chart_type:
            if why := type_problem(kind, c, spec, p):
                st.warning(f"Not changed: {why}")
            else:
                c.chart_type = kind
        c.width = "full" if d.selectbox("Width", ["Half", "Full"], int(c.width == "full"), key=f"cw-{k}") == "Full" else "half"
        a, b, d = st.columns(3)
        ms = a.multiselect("Values (KPIs)", names, [n for n in c.measures if n in names], key=f"cm-{k}", max_selections=4)
        if ms:
            c.measures = ms
        else:
            st.warning("Choose at least one value.")
        if c.chart_type != "gauge":
            c.dimension = b.selectbox("Category", dims, dims.index(c.dimension) if c.dimension in dims else 0, key=f"cd-{k}")
            if c.dimension == spec.date_column:
                c.date_grain = d.selectbox("Time step", list(GRAIN_LABELS), list(GRAIN_LABELS).index(c.date_grain or "month"), format_func=GRAIN_LABELS.get, key=f"cg-{k}")
                c.top_n, c.sort = None, "category"
            else:
                c.date_grain = None
                n = d.number_input("Show only the top (0 = all)", 0, 100, c.top_n or 0, key=f"cn-{k}")
                c.top_n = int(n) or None
                c.sort = a.selectbox("Order", list(SORTS), list(SORTS).index(c.sort), format_func=SORTS.get, key=f"co-{k}")
            if c.chart_type not in ("pie", "donut", "combo"):
                small = [x.name for x in p.dimensions if x.unique <= 12 and x.name != c.dimension]
                opts = ["None", *small]
                pick = b.selectbox("Split by", opts, opts.index(c.series) if c.series in opts else 0, key=f"cs-{k}")
                c.series = None if pick == "None" else pick
        if c.reason:
            st.caption(c.reason)
        for n, f in enumerate(list(c.filters)):
            x, y = st.columns([5, 1])
            x.caption(f"Filter: {filter_text(f)}")
            if y.button("Remove filter", key=f"cfr-{k}-{n}"):
                c.filters.pop(n)
                state.touch()
                st.rerun()
        if st.toggle("Add a filter for this chart only", key=f"cft-{k}"):
            if f := filter_editor(s.data, spec, f"cf-{k}"):
                c.filters.append(f)
                state.touch()
                st.rerun()
    a, b, d, _ = st.columns([1, 1, 1.2, 3])
    if a.button("Move up", key=f"cu-{k}", disabled=i == 0, icon=":material/arrow_upward:"):
        _apply([edit("move_chart", target=c.id, position="up")], "Moved a chart")
    if b.button("Move down", key=f"cv-{k}", disabled=i == len(spec.charts) - 1, icon=":material/arrow_downward:"):
        _apply([edit("move_chart", target=c.id, position="down")], "Moved a chart")
    if d.button("Remove chart", key=f"cr-{k}", icon=":material/delete:"):
        _apply([edit("remove_chart", target=c.id)], f"Removed chart {c.title}")


def _slicers() -> None:
    s = st.session_state
    spec, p, rev = s.spec, s.data.profile, s.rev
    st.markdown("**Slicers** let the reader filter the whole page.")
    for x in list(spec.slicers):
        with st.container(border=True):
            a, b, c, d = st.columns([2, 1.5, 3, 1], vertical_alignment="bottom")
            a.markdown(f"**{x.label}**  \n:gray[{x.column}]")
            col = p.col(x.column)
            can_range = x.date_part in (None, "date") and (col.is_numeric or col.dtype == "date")
            modes = {"multi": "Several values", "single": "One value"} if not can_range or col.is_numeric else {}
            modes |= {"range": "Range"} if can_range else {}
            x.mode = b.selectbox("Selection", list(modes), list(modes).index(x.mode) if x.mode in modes else 0, format_func=modes.get, key=f"sm-{x.id}-{rev}")
            if x.mode != "range":
                opts = slicer_options(x, s.data.df)
                keep = [v for v in x.default_values if v in opts]
                x.default_values = c.multiselect("Selected at the start", opts[:2000], keep[:1] if x.mode == "single" else keep, placeholder="All",
                                                 key=f"sd-{x.id}-{x.mode}-{rev}", max_selections=1 if x.mode == "single" else None)
            elif x.default_values and len(x.default_values) != 2:
                x.default_values = []
            if d.button("Remove", key=f"sr-{x.id}-{rev}", icon=":material/delete:"):
                state.remember()
                spec.slicers.remove(x)
                state.touch()
                st.rerun()
    used = {(x.column, x.date_part) for x in spec.slicers}
    options = [(spec.date_column, q) for q in ("year", "quarter", "month", "date")] if spec.date_column else []
    options += [(c.name, None) for c in p.columns if c.name != spec.date_column and c.dtype != "text" and not (c.semantic == "id" and c.unique > 200)]
    options = [o for o in options if o not in used]
    a, b = st.columns([4, 1], vertical_alignment="bottom")
    pick = a.selectbox("Add a slicer", options, index=None, placeholder="Choose a column",
                       format_func=lambda o: f"{o[0]} ({o[1]})" if o[1] else o[0], key=f"sa-{rev}")
    if b.button("Add slicer", icon=":material/add:", disabled=pick is None, width="stretch"):
        col = p.col(pick[0])
        mode = "range" if pick[1] == "date" or (pick[1] is None and col.is_numeric and col.unique > 30) else "multi"
        if made := make_slicer(DraftSlicer(column=pick[0], date_part=pick[1], mode=mode, default_values=[]), spec, p, []):
            state.remember()
            spec.slicers.append(SlicerSpec(**made.model_dump()))
            state.touch()
            st.rerun()

    st.divider()
    st.markdown("**Page filters** always apply. The reader sees only what passes them.")
    for n, f in enumerate(list(spec.filters)):
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.write(filter_text(f))
        if b.button("Remove", key=f"fr-{n}-{rev}", icon=":material/delete:"):
            state.remember()
            spec.filters.pop(n)
            state.touch()
            st.rerun()
    if st.toggle("Add a page filter", key=f"pf-{rev}"):
        if f := filter_editor(s.data, spec, f"pf-{rev}"):
            state.remember()
            spec.filters.append(f)
            state.touch()
            st.rerun()


def _look() -> None:
    s = st.session_state
    spec, p, rev = s.spec, s.data.profile, s.rev
    lay = spec.layout
    a, b = st.columns(2)
    with a:
        st.markdown("**Layout**")
        lay.template = st.selectbox("Dashboard style", list(TEMPLATE_LABELS), list(TEMPLATE_LABELS).index(lay.template), format_func=TEMPLATE_LABELS.get, key=f"lt-{rev}")
        per, lead = STYLES[lay.template]
        st.caption(f"{per} charts per row" + (", with the first chart across the page." if lead else "."))
        lay.slicer_position = "left" if st.radio("Slicers", ["At the top", "On the left"], int(lay.slicer_position == "left"), horizontal=True, key=f"ls-{rev}") == "On the left" else "top"
        lay.compact_kpis = st.toggle("Compact KPI cards", lay.compact_kpis, key=f"lk-{rev}")
        table = st.toggle("Detail table at the bottom", lay.detail_table, key=f"ld-{rev}")
        if table != lay.detail_table:
            lay.detail_table = table
            sync_detail_table(spec, p)
            state.touch()
            st.rerun()
    with b:
        st.markdown("**Theme**")
        names = [*THEMES, "Custom"]
        cur = spec.theme.name if spec.theme.name in names else "Custom"
        pick = st.selectbox("Colours", names, names.index(cur), key=f"th-{rev}")
        if pick == "Custom":
            x, y, z = st.columns(3)
            accent = x.color_picker("Highlight", spec.theme.accent, key=f"ta-{rev}")
            bg = y.color_picker("Background", spec.theme.background, key=f"tb-{rev}")
            if z.button("Use colours", key=f"tu-{rev}") or cur != "Custom":
                spec.theme = custom_theme(accent, bg)
        elif pick != spec.theme.name:
            spec.theme = THEMES[pick].model_copy(deep=True)
        swatches([spec.theme.background, spec.theme.card, *spec.theme.palette[:6]])
        if spec.date_column:
            dates = [c.name for c in p.dates]
            if len(dates) > 1:
                new = st.selectbox("Main date column", dates, dates.index(spec.date_column), key=f"dc-{rev}", help="Drives the Year, Month and Quarter fields.")
                if new != spec.date_column:
                    old, spec.date_column = spec.date_column, new
                    for c in spec.charts:
                        c.dimension = new if c.dimension == old else c.dimension
                    for x in spec.slicers:
                        x.column = new if x.column == old else x.column
                    spec.filters = [f for f in spec.filters if f.column != old]
                    state.touch()
                    st.rerun()
        spec.currency_symbol = st.text_input("Currency symbol (optional)", spec.currency_symbol, max_chars=3, key=f"cu-{rev}", placeholder="₹, $ or €").strip()
