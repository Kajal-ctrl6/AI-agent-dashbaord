"""BI Agent — AI Dashboard Builder. Start with:  streamlit run app.py"""
from __future__ import annotations

import streamlit as st

import config
from ui import pages, state, styles

st.set_page_config(page_title="BI Agent", page_icon="📊", layout="wide")
config.ensure_dirs()
state.init()
styles.inject()

st.session_state.pages = {
    "home": st.Page(pages.home, title="Home", icon=":material/home:", default=True),
    "new": st.Page(pages.new_dashboard, title="New Dashboard", icon=":material/add_chart:", url_path="new"),
    "projects": st.Page(pages.my_projects, title="My Projects", icon=":material/folder:", url_path="projects"),
    "explorer": st.Page(pages.explorer, title="Data Explorer", icon=":material/table_view:", url_path="explorer"),
    "history": st.Page(pages.history, title="Dashboard History", icon=":material/history:", url_path="history"),
    "settings": st.Page(pages.settings, title="Settings", icon=":material/settings:", url_path="settings"),
}
current = st.navigation(list(st.session_state.pages.values()))
with st.sidebar:
    st.html('<div class="bi-brand"><span>◆</span> BI Agent</div><div class="bi-muted">AI Dashboard Builder</div>')
    st.caption(f"AI: {config.openai_model()}" if config.ai_enabled() else "Offline mode (no API key)")
current.run()
