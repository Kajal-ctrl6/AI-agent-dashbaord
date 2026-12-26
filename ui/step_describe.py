"""Step 2: automatic plan, or a plan from a description."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import config
from ui import state
from ui.common import questions

EXAMPLES = {
    "Sales": "Build me a professional sales dashboard with total revenue, profit margin, monthly sales trend, regional performance, "
             "top 10 products, and slicers for year, region and category. Use a black and emerald green theme.",
    "HR": "Create an HR dashboard with headcount, attrition rate, average salary, headcount by department and gender, average salary by "
          "department and new hires over time. Add slicers for department and location. Use a light blue theme.",
    "Inventory": "Build an inventory dashboard with total stock, inventory value and number of products. Show inventory value by category, "
                 "stock by warehouse as a donut chart and top 10 products by inventory value. Add slicers for category and warehouse.",
}
_HINT = """Create a sales performance dashboard using a dark green and black theme.

KPIs:
- Total Sales
- Profit Margin

Charts:
- Monthly sales trend as a line chart
- Top 10 products by revenue

Slicers: Year, Region"""


def _make(mode: str, prompt: str = "") -> None:
    try:
        with st.spinner("Planning the dashboard…"):
            state.generate(mode, prompt)
    except OSError as exc:
        st.error(f"The project could not be saved on this computer: {exc}")
        return
    state.go(2)
    st.rerun()


def render() -> None:
    s = st.session_state
    if s.data is None:
        state.go(0)
        st.rerun()
    st.subheader("What should the dashboard show?")
    state.ensure_insight()
    with st.expander(f"What I understood about {s.file_name}", expanded=s.spec is None):
        st.write(s.insight.summary)
        st.dataframe(pd.DataFrame([{"Column": c.column, "Role": c.role.capitalize(), "Meaning": c.meaning} for c in s.insight.columns]), hide_index=True, height=220)
        for n in s.insight.quality_notes[:6]:
            st.caption(f"• {n}")
        st.caption(f"Source: {s.insight_source}, based on column statistics.")

    if s.spec is not None:
        st.info("You already have a plan. Making a new one replaces it; earlier versions stay in Dashboard History.")
    a, b = st.columns([1, 1.7])
    with a.container(border=True, key="card-auto"):
        st.markdown("#### Let the app decide")
        st.write("The app picks suitable KPIs, charts and slicers from your columns. You can change everything afterwards.")
        if st.button("Generate Dashboard Automatically", type="primary", icon=":material/auto_awesome:", width="stretch"):
            s.overrides = {}
            _make("auto")
    with b.container(border=True, key="card-prompt"):
        st.markdown("#### Describe Your Dream Dashboard")
        c = st.columns(3)
        for col, (name, text) in zip(c, EXAMPLES.items()):
            if col.button(f"{name} example", key=f"ex-{name}", width="stretch"):
                s["prompt_box"] = text
        if "prompt_box" not in s:
            s["prompt_box"] = s.prompt
        text = st.text_area("Describe Your Dream Dashboard", key="prompt_box", height=230, placeholder=_HINT, label_visibility="collapsed", max_chars=6000)
        if st.button("Create the plan", type="primary", icon=":material/draw:", disabled=not text.strip(), width="stretch"):
            s.overrides = {}
            _make("prompt", text.strip())
        st.caption(f"AI: {config.openai_model()}" if config.ai_enabled() else
                   "Working offline with the built-in parser. Short lists work best. Add an OpenAI key in Settings for free-form text.")
    if st.button("Back", icon=":material/arrow_back:"):
        state.go(0)
        st.rerun()


def ask_again(key: str) -> None:
    """Questions about unclear words in the description; answers rebuild the plan."""
    s = st.session_state
    if picks := questions(s.issues, key):
        s.overrides = {**s.overrides, **picks}
        _make(s.mode or "prompt", s.prompt)
