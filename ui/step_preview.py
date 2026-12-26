"""Step 4: interactive preview and changes in plain English."""
from __future__ import annotations

import streamlit as st

from agents.refinement_agent import apply_operations, plan_edits
from dashboard.specification import Issue
from ui import state
from ui.common import questions, render_preview
from utils.llm_client import get_llm

IDEAS = ["Move slicers to the left", "Add a year over year growth KPI", "Show only the top 5 products", "Make the KPI cards compact", "Use a dark blue theme"]


def _refine(message: str, overrides: dict[str, str] | None = None) -> None:
    s = st.session_state
    with st.spinner("Changing the dashboard…"):
        plan, issues, _ = plan_edits(message, s.spec, s.data.profile, get_llm(), overrides)
        r = apply_operations(plan.operations, s.spec, s.data.profile)
    issues += r.issues
    lines = [f"✓ {c}" for c in r.changes]
    lines += [f"{'Question: ' if i.level == 'question' else 'Not done: ' if i.level == 'warning' else 'Note: '}{i.message}{' ' + i.suggestion if i.suggestion else ''}" for i in issues]
    if r.changes:
        state.replace_spec(r.spec, message)
    s.chat = s.chat + ([{"role": "user", "text": message}] if overrides is None else []) + [{"role": "assistant", "text": "  \n".join(lines) or "Nothing changed."}]
    asks = [i for i in issues if i.level == "question" and i.options]
    s.pending = {"message": message, "issues": [i.model_dump() for i in asks]} if asks else None


def render() -> None:
    s = st.session_state
    if s.spec is None:
        state.go(0)
        st.rerun()
    a, b, c, d = st.columns([3.4, 1, 1.1, 1.5], vertical_alignment="bottom")
    a.subheader("Preview and refine")
    if b.button("Undo", disabled=not s.past, icon=":material/undo:", width="stretch"):
        state.undo()
        s.chat = s.chat + [{"role": "assistant", "text": "✓ Undid the last change."}]
        st.rerun()
    if c.button("Edit plan", icon=":material/tune:", width="stretch"):
        state.go(2)
        st.rerun()
    if d.button("Export to Power BI", type="primary", icon=":material/arrow_forward:", width="stretch"):
        state.go(4)
        st.rerun()

    with st.container(border=True, key="card-chat"):
        st.markdown("**Change it in plain English**")
        for m in s.chat[-4:]:
            with st.chat_message(m["role"]):
                st.markdown(m["text"].replace("$", "\\$"))
        if s.pending:
            if picks := questions([Issue(**i) for i in s.pending["issues"]], "chat"):
                message, s.pending = s.pending["message"], None
                _refine(message, picks)
                st.rerun()
        if not s.chat:
            idea = st.pills("Ideas", IDEAS, label_visibility="collapsed", key=f"ideas-{s.rev}")
            if idea:
                _refine(idea)
                st.rerun()
        if text := st.chat_input("For example: change the donut chart to a bar chart", max_chars=1000):
            _refine(text)
            st.rerun()
    render_preview(s.spec, s.data, s.rev)
    st.caption("The preview uses all rows of your data. Fonts and spacing differ slightly in Power BI.")
