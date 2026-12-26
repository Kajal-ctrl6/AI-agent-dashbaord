"""Everything the wizard remembers between clicks. The only module that owns st.session_state names."""
from __future__ import annotations

import streamlit as st

from agents.business_intelligence_agent import analyse, automatic_draft
from agents.prompt_parser_agent import parse_prompt
from agents.validation_agent import build_spec
from dashboard.specification import DashboardSpec, Issue
from utils import project_store
from utils.llm_client import get_llm

STEPS = ["Upload data", "Describe the dashboard", "Check the plan", "Preview and refine", "Export to Power BI"]

_DEFAULTS = {"step": 0, "file_name": None, "file_bytes": None, "source": None, "raw": None, "data": None, "insight": None,
             "insight_source": "", "spec": None, "issues": [], "plan_source": "", "mode": None, "prompt": "", "overrides": {},
             "pid": None, "past": [], "chat": [], "pending": None, "rev": 0, "last_export": None, "upload_rev": 0}


def init() -> None:
    for k, v in _DEFAULTS.items():
        if k not in st.session_state:
            st.session_state[k] = v.copy() if isinstance(v, (list, dict)) else v


def reset() -> None:
    rev, up = st.session_state.get("rev", 0), st.session_state.get("upload_rev", 0)
    for k, v in _DEFAULTS.items():
        st.session_state[k] = v.copy() if isinstance(v, (list, dict)) else v
    st.session_state.rev, st.session_state.upload_rev = rev + 1, up + 1


def go(step: int) -> None:
    st.session_state.step = step


def touch() -> None:
    """Give the editors new keys so they show the changed specification."""
    st.session_state.rev += 1


def remember() -> None:
    """Keep the present specification for Undo."""
    st.session_state.past = (st.session_state.past + [st.session_state.spec.model_copy(deep=True)])[-20:]


def undo() -> None:
    if st.session_state.past:
        st.session_state.spec = st.session_state.past.pop()
        save("Undo")
        touch()


def save(note: str = "Edited") -> None:
    if st.session_state.pid:
        try:
            project_store.save(st.session_state.pid, st.session_state.spec, note)
        except (OSError, project_store.ProjectError) as exc:
            st.toast(f"The project could not be saved: {exc}", icon="⚠️")


def set_data(source: project_store.Source, raw, data) -> None:
    s = st.session_state
    s.source, s.raw, s.data = source, raw, data
    s.insight = None


def ensure_insight() -> None:
    s = st.session_state
    if s.insight is None:
        with st.spinner("Reading the columns…"):
            s.insight, s.insight_source = analyse(s.data.profile, get_llm())


def generate(mode: str, prompt: str = "") -> None:
    """Make a new plan, automatically or from the description."""
    s = st.session_state
    llm = get_llm()
    if mode == "prompt":
        draft, issues, s.plan_source = parse_prompt(prompt, s.data.profile, llm, s.overrides)
    else:
        draft, s.plan_source, warning = automatic_draft(s.data.profile, llm)
        issues = [Issue(level="warning", message=warning)] if warning else []
    spec, more = build_spec(draft, s.data.profile, s.overrides)
    seen: set[str] = set()
    s.issues = [i for i in issues + more if not (i.message in seen or seen.add(i.message))]
    s.spec, s.mode, s.prompt = spec, mode, prompt
    s.past, s.chat, s.pending, s.last_export = [], [], None, None
    note = "Automatic plan" if mode == "auto" else "Plan from description"
    if s.pid:
        save(note)
    else:
        s.pid = project_store.create(spec, s.source, s.file_bytes, len(s.data.df), note)
    touch()


def open_project(pid: str) -> None:
    p = project_store.load(pid)
    reset()
    s = st.session_state
    s.file_name, s.file_bytes = p.source.file_name, project_store.source_bytes(pid)
    s.source, s.data, s.raw = p.source, p.data, project_store.load_raw(p.source, s.file_bytes)
    s.spec, s.pid, s.step = p.spec, pid, 3


def replace_spec(spec: DashboardSpec, note: str) -> None:
    remember()
    st.session_state.spec = spec
    save(note)
    touch()
