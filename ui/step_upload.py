"""Step 1: upload, sheets, column names and types, data profile."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import config
from agents.data_profiler import quality_issues, suggest_columns
from ui import state
from ui.common import date_columns
from utils.excel_reader import FileReadError, combine_sheets, list_sheets, read_table
from utils.helpers import fingerprint, plural
from utils.project_store import Source, prepare_source

TYPES = {"integer": "Whole number", "decimal": "Decimal number", "date": "Date", "category": "Category", "text": "Text", "boolean": "Yes/No"}
SAMPLES = {"Sales_Data.xlsx": "Sales orders", "HR_Employees.csv": "HR employees", "Inventory.xlsx": "Inventory"}


@st.cache_data(show_spinner=False, max_entries=8)
def _sheets(name: str, data: bytes) -> list[str]:
    return list_sheets(name, data)


@st.cache_data(show_spinner="Reading the file…", max_entries=8)
def _read(name: str, data: bytes, sheets: tuple[str, ...]) -> tuple[pd.DataFrame, str]:
    if len(sheets) > 1:
        return combine_sheets({s: read_table(name, data, s) for s in sheets})
    return read_table(name, data, sheets[0] if sheets else None), ""


@st.cache_data(show_spinner="Checking the columns…", max_entries=8)
def _suggest(raw: pd.DataFrame) -> pd.DataFrame:
    return suggest_columns(raw)


@st.cache_data(show_spinner="Preparing the data…", max_entries=12)
def _prepare(source_json: str, raw: pd.DataFrame):
    return prepare_source(Source.model_validate_json(source_json), raw)


def _take(name: str, data: bytes) -> None:
    state.reset()
    st.session_state.file_name, st.session_state.file_bytes = name, data


def render() -> None:
    s = st.session_state
    st.subheader("Upload your data")
    up = st.file_uploader("Excel or CSV file", type=[e[1:] for e in config.SUPPORTED_EXTENSIONS], key=f"up-{s.upload_rev}",
                          help="Your file is read on this computer. The original is never changed.")
    if up is not None and fingerprint(up.name, up.size, up.file_id) != s.get("seen_upload"):
        s.seen_upload = fingerprint(up.name, up.size, up.file_id)
        name, data, seen, rev = up.name, up.getvalue(), s.seen_upload, s.upload_rev
        _take(name, data)
        s.seen_upload, s.upload_rev = seen, rev  # keep the uploader showing this file
    if not s.file_bytes:
        st.caption("No file at hand? Try one of these examples:")
        for c, (f, label) in zip(st.columns([1, 1, 1, 3]), SAMPLES.items()):
            if c.button(label, key=f"sample-{f}", icon=":material/table_chart:", width="stretch"):
                _take(f, (config.SAMPLES_DIR / f).read_bytes())
                st.rerun()
        return

    try:
        sheets = _sheets(s.file_name, s.file_bytes)
        picked: list[str] = []
        if len(sheets) > 1:
            before = s.source.sheets if s.source else sheets[:1]
            picked = st.multiselect("Sheets to use", sheets, default=[x for x in before if x in sheets], key=f"sheets-{s.rev}",
                                    help="Several sheets are stacked when they have the same columns, or joined when they share one key column.")
            if not picked:
                st.info("Choose at least one sheet.")
                return
        elif sheets:
            picked = sheets
        raw, note = _read(s.file_name, s.file_bytes, tuple(picked))
    except FileReadError as exc:
        st.error(str(exc))
        if st.button("Choose another file"):
            state.reset()
            st.rerun()
        return
    if note:
        st.info(note)

    same = s.source and s.source.sheets == picked
    columns = pd.DataFrame(s.source.columns) if same and s.source.columns else _suggest(raw)
    edit_key = f"cols-{s.rev}-{fingerprint(s.file_name, *picked)}"

    with st.expander("Reading options"):
        a, b = st.columns(2)
        dup = a.toggle("Remove exact duplicate rows", value=bool(s.source and s.source.remove_duplicates), key=f"dup-{s.rev}")
        orders = {None: "Detect automatically", "dmy": "Day first (31/12/2025)", "mdy": "Month first (12/31/2025)"}
        order = b.selectbox("Date order", list(orders), format_func=orders.get, key=f"order-{s.rev}",
                            index=list(orders).index(s.source.date_order) if s.source and s.source.date_order in orders else 0)

    tab_prev, tab_cols, tab_prof = st.tabs(["Data preview", "Columns and types", "Data profile"])
    with tab_cols:
        st.caption("Change a name or type here if the app guessed wrong. Untick columns you do not need.")
        base_key = edit_key + "-base"
        if base_key not in s:
            s[base_key] = columns
        edited = st.data_editor(s[base_key], key=edit_key, hide_index=True, num_rows="fixed", disabled=["original"], column_config={
            "original": st.column_config.TextColumn("Name in your file"), "name": st.column_config.TextColumn("Name in the report", required=True),
            "type": st.column_config.SelectboxColumn("Type", options=list(TYPES), format_func=TYPES.get, required=True),
            "keep": st.column_config.CheckboxColumn("Use")})
    source = Source(file_name=s.file_name, sheets=picked, columns=edited.to_dict("records"), remove_duplicates=dup, date_order=order)
    try:
        data = _prepare(source.model_dump_json(), raw)
    except ValueError as exc:
        st.error(str(exc))
        return
    changed = s.source is None or s.source != source
    if changed:
        state.set_data(source, raw, data)
    p = data.profile

    with tab_prev:
        for c, (k, v) in zip(st.columns(4), {"Rows": f"{p.n_rows:,}", "Columns": p.n_cols, "Blank cells": f"{p.missing_cells:,}",
                                              "Duplicate rows": f"{p.duplicate_rows:,}"}.items()):
            c.metric(k, v)
        st.dataframe(data.df.head(200), hide_index=True, height=330, column_config=date_columns(data.df))
        st.caption(f"{s.file_name}: the first 200 rows, after preparation.")
    with tab_prof:
        for t, label in (("date", "Date columns"), ("num", "Number columns"), ("cat", "Category and text columns")):
            names = [c.name for c in p.columns if (c.dtype == "date" if t == "date" else c.is_numeric if t == "num" else c.dtype in ("category", "text", "boolean"))]
            st.markdown(f"**{label}:** {', '.join(names) or 'none'}")
        st.dataframe(pd.DataFrame([{"Column": c.name, "Type": TYPES.get(c.dtype, c.dtype), "Blank": c.missing, "Distinct": c.unique,
                                    "Smallest": c.minimum if c.is_numeric else None, "Average": c.mean, "Largest": c.maximum if c.is_numeric else None,
                                    "From": c.date_min, "To": c.date_max, "Examples": "" if c.personal else ", ".join(c.examples[:3])} for c in p.columns]), hide_index=True)
        found = quality_issues(p, data.df)
        st.markdown(f"**Data quality: {plural(len(found), 'finding')}**")
        if found:
            st.dataframe(pd.DataFrame(found).rename(columns=str.capitalize), hide_index=True)
        if data.log:
            with st.expander("What was changed while preparing"):
                st.markdown("\n".join(f"- {x}" for x in data.log))

    a, b, _ = st.columns([1.3, 1.3, 4])
    if a.button("Continue", type="primary", icon=":material/arrow_forward:", width="stretch"):
        if s.spec is not None and changed_types(s.spec, data):
            s.spec, s.pid = None, None
            st.toast("The columns changed, so a new plan is needed.")
        state.go(1)
        st.rerun()
    if b.button("Use another file", width="stretch"):
        state.reset()
        st.rerun()


def changed_types(spec, data) -> bool:
    from agents.validation_agent import spec_problems
    return bool(spec_problems(spec, data.profile))
