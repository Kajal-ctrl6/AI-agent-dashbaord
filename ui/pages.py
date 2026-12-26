"""Home, New Dashboard, My Projects, Data Explorer, Dashboard History and Settings."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config
from dashboard.measures import date_parts
from powerbi import publisher
from ui import state, step_describe, step_export, step_plan, step_preview, step_upload
from ui.common import PLOTLY, date_columns
from ui.styles import hero, muted, steps
from utils import project_store
from utils.helpers import plural
from utils.llm_client import LLMError, get_llm


def _open(pid: str) -> None:
    try:
        with st.spinner("Opening…"):
            state.open_project(pid)
    except (project_store.ProjectError, ValueError, OSError) as exc:
        st.error(str(exc))
        return
    st.switch_page(st.session_state.pages["new"])


def home() -> None:
    hero("Excel to Power BI", "Describe your dashboard. Get a real, editable Power BI report.",
         "Upload an Excel or CSV file, say what you want in plain English, check the preview and export a project for Power BI Desktop.")
    a, _ = st.columns([1.2, 4])
    if a.button("Create a dashboard", type="primary", icon=":material/add:", width="stretch"):
        state.reset()
        st.switch_page(st.session_state.pages["new"])
    st.write("")
    for c, (icon, t, d) in zip(st.columns(4), [
            ("upload_file", "1. Upload", "Excel or CSV. Sheets, types and quality are checked."),
            ("draw", "2. Describe", "Write what you want, or let the app decide."),
            ("dashboard", "3. Refine", "Try the slicers and change things by chatting."),
            ("bolt", "4. Export", "Open the project in Power BI Desktop and keep editing.")]):
        with c.container(border=True, key=f"card-{icon}", height="stretch"):
            st.markdown(f":material/{icon}: **{t}**")
            muted(d)
    projects = project_store.list_projects()
    if projects:
        st.subheader("Recent projects")
        _cards(projects[:3], "home")


def new_dashboard() -> None:
    s = st.session_state
    a, b = st.columns([5, 1.2], vertical_alignment="center")
    a.title("New Dashboard" if not s.spec else s.spec.title)
    if s.file_bytes and b.button("Start over", icon=":material/restart_alt:", width="stretch", help="The current project stays in My Projects."):
        state.reset()
        st.rerun()
    steps(state.STEPS, s.step)
    [step_upload, step_describe, step_plan, step_preview, step_export][s.step].render()


def _cards(projects: list[project_store.ProjectMeta], key: str) -> None:
    for start in range(0, len(projects), 3):
        for c, m in zip(st.columns(3), projects[start:start + 3]):
            with c.container(border=True, key=f"card-{key}-{m.id}"):
                st.markdown(f"**{m.name}**")
                st.caption(f"{m.dataset} · {m.rows:,} rows  \n{plural(len(m.kpis), 'KPI')} · {plural(m.n_charts, 'chart')} · {m.theme}  \n{m.export_status} · changed {m.updated}")
                if st.button("Open", key=f"open-{key}-{m.id}", icon=":material/folder_open:"):
                    _open(m.id)


def my_projects() -> None:
    st.title("My Projects")
    projects = project_store.list_projects()
    if not projects:
        st.info("No projects yet. Create your first dashboard under New Dashboard.")
        return
    q = st.text_input("Search", placeholder="Name or file").lower()
    hits = [m for m in projects if q in m.name.lower() or q in m.dataset.lower()]
    _cards(hits, "mine")
    if not hits:
        st.info("Nothing matches this search.")


def history() -> None:
    st.title("Dashboard History")
    st.caption("Saved only on this computer. API keys are never stored here.")
    projects = project_store.list_projects()
    if not projects:
        st.info("Nothing here yet.")
        return
    st.dataframe(pd.DataFrame([{"Dashboard": m.name, "Dataset": m.dataset, "Created": m.created, "Changed": m.updated, "KPIs": ", ".join(m.kpis),
                                "Charts": m.n_charts, "Theme": m.theme, "Export": m.export_status, "Exported": m.exported} for m in projects]), hide_index=True)
    pick = st.selectbox("Dashboard", projects, format_func=lambda m: f"{m.name} ({m.created})")
    a, b, _ = st.columns([1.5, 1, 3])
    if a.button("Open and regenerate", type="primary", icon=":material/folder_open:"):
        _open(pick.id)
    with b.popover("Delete", icon=":material/delete:"):
        st.write(f"Delete **{pick.name}** and its copy of {pick.dataset}? Exported Power BI folders stay. This cannot be undone.")
        if st.button("Yes, delete it"):
            project_store.delete(pick.id)
            if st.session_state.pid == pick.id:
                state.reset()
            st.rerun()
    st.markdown("**Versions of this dashboard**")
    versions = project_store.versions(pick.id)
    for i, v in reversed(list(enumerate(versions))):
        x, y = st.columns([5, 1], vertical_alignment="center")
        x.write(f"{v.when} · {v.note}")
        if i < len(versions) - 1 and y.button("Restore", key=f"rs-{pick.id}-{i}"):
            project_store.save(pick.id, v.spec, f"Restored the version of {v.when}")
            _open(pick.id)


def explorer() -> None:
    s = st.session_state
    st.title("Data Explorer")
    if s.data is None:
        st.info("Upload a file under New Dashboard, or open a project, to explore its data here.")
        return
    df, p = s.data.df, s.data.profile
    st.caption(f"{s.file_name} · {p.n_rows:,} rows · {p.n_cols} columns")
    a, b = st.tabs(["Columns", "Rows"])
    with a:
        name = st.selectbox("Column", list(df.columns), next((i for i, c in enumerate(p.columns) if c.semantic != "id"), 0))
        c = p.col(name)
        stats = {"Type": step_upload.TYPES.get(c.dtype, c.dtype), "Blank": f"{c.missing:,}", "Distinct": f"{c.unique:,}"}
        if c.is_numeric:
            stats |= {"Smallest": f"{c.minimum:,.2f}", "Average": f"{c.mean:,.2f}", "Largest": f"{c.maximum:,.2f}"} if c.mean is not None else {}
        elif c.date_min:
            stats |= {"From": c.date_min, "To": c.date_max}
        for col, (k, v) in zip(st.columns(len(stats)), stats.items()):
            col.metric(k, v)
        v = df[name].dropna()
        if v.empty:
            st.info("This column has no values.")
            return
        fig = go.Figure()
        if c.dtype == "date":
            n = date_parts(v, "month").value_counts().sort_index()
            fig.add_scatter(x=n.index, y=n.values, mode="lines", line=dict(color="#00D995", width=2.5), hovertemplate="%{x|%b %Y}: %{y:,} rows<extra></extra>")
            title = "Rows per month"
        elif c.is_numeric and c.unique > 15:
            fig.add_histogram(x=v.astype(float), nbinsx=40, marker_color="#00D995", hovertemplate="%{x}: %{y:,} rows<extra></extra>")
            title = f"Distribution of {name}"
        else:
            n = v.astype(str).value_counts().head(20)[::-1]
            fig.add_bar(x=n.values, y=n.index, orientation="h", marker_color="#00D995", text=[f"{i:,}" for i in n.values], textposition="outside",
                        cliponaxis=False, hovertemplate="%{y}: %{x:,} rows<extra></extra>")
            fig.update_yaxes(type="category")
            title = "Rows per value" + (" (20 most common)" if c.unique > 20 else "")
        fig.update_layout(title=title, height=420, margin=dict(l=10, r=50, t=50, b=10), paper_bgcolor="#101C17", plot_bgcolor="#101C17",
                          font=dict(color="#9AA9A1"), title_font_color="#F4F7F5", bargap=0.2, barcornerradius=4)
        fig.update_xaxes(gridcolor="#1E3329", zeroline=False)
        fig.update_yaxes(gridcolor="#1E3329", zeroline=False, automargin=True)
        st.plotly_chart(fig, theme=None, config=PLOTLY, key=f"ex-{name}")
    with b:
        x, y = st.columns(2)
        col = x.selectbox("Search in", ["All columns", *df.columns])
        q = y.text_input("Contains")
        rows = df
        if q:
            look = df if col == "All columns" else df[[col]]
            rows = df[look.astype(str).apply(lambda t: t.str.contains(q, case=False, regex=False)).any(axis=1)]
        st.caption(f"{len(rows):,} rows" + (", first 1,000 shown" if len(rows) > 1000 else ""))
        st.dataframe(rows.head(1000), hide_index=True, height=480, column_config=date_columns(rows))


def settings() -> None:
    st.title("Settings")
    with st.container(border=True, key="card-ai"):
        st.markdown("#### OpenAI")
        if config.ai_enabled():
            st.success(f"Connected through your .env file. Model: {config.openai_model()}")
            if st.button("Test the connection"):
                from pydantic import BaseModel

                class Ping(BaseModel):
                    ok: bool
                try:
                    with st.spinner("Asking OpenAI…"):
                        get_llm().parse("Answer with ok = true.", "ping", Ping)
                    st.success("It works.")
                except LLMError as exc:
                    st.error(f"It did not work: {exc}.")
        else:
            st.info("Offline mode. The app works fully without a key, using built-in rules. With a key it understands longer, free-form descriptions better.")
            st.markdown("1. Copy the file **.env.example** in the app folder and name the copy **.env**.\n"
                        "2. Open .env in Notepad and put your key after `OPENAI_API_KEY=`.\n3. Close the app window and start it again.")
        st.caption("Only column names, types and statistics are sent to OpenAI. Rows are never sent, and columns that look personal are sent without examples.")
    with st.container(border=True, key="card-pbi"):
        st.markdown("#### Power BI service (optional)")
        st.write("Publishing is available." if publisher.token() else "Off. Reports on your own PC do not need it, nor a Power BI Pro licence.")
    with st.container(border=True, key="card-store"):
        st.markdown("#### Storage")
        st.write(f"Projects: `{config.PROJECTS_DIR}`  \nExports: `{config.EXPORTS_DIR}`")
        st.caption(f"Largest upload: {config.MAX_FILE_SIZE_MB} MB. {config.APP_NAME}, version {config.APP_VERSION}.")
