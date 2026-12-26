"""Step 5: write the Power BI project and offer every file."""
from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

import config
from agents.business_intelligence_agent import analyse
from agents.validation_agent import spec_problems, types_of
from powerbi import publisher
from powerbi.exporter import ExportError, companion_files, export_project, safe_file_name, zip_project
from ui import state
from utils import project_store, reports

EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _export(target: Path, mode: str, overwrite: bool) -> None:
    s = st.session_state
    p, types = s.data.profile, types_of(s.data.profile)
    insight = s.insight or analyse(p, None)[0]
    r = export_project(s.spec, s.data.df, types, p.table_name, target, data_mode=mode, overwrite=overwrite)
    extra = companion_files(s.spec, p.table_name, types)
    extra |= {"Prepared data.xlsx": reports.prepared_excel(s.data), "Data quality report.html": reports.quality_report(s.data),
              "Analysis summary.html": reports.analysis_summary(s.spec, s.data, insight, s.issues)}
    s.last_export = {"zip": zip_project(r, extra), "extra": extra, "pbip": str(r.pbip), "folder": str(r.folder), "linked": bool(r.linked_csv),
                     "checks": r.validation, "spec": s.spec.model_dump(), "name": r.pbip.stem}
    if s.pid:
        state.save("Exported")
        project_store.mark_exported(s.pid)


def render() -> None:
    s = st.session_state
    if s.spec is None:
        state.go(0)
        st.rerun()
    st.subheader("Export to Power BI")
    if problems := spec_problems(s.spec, s.data.profile):
        for x in problems:
            st.error(x)
        st.button("Back to the plan", on_click=state.go, args=(2,))
        return

    name = safe_file_name(s.spec.title)
    with st.container(border=True, key="card-export"):
        a, b = st.columns(2)
        base = a.text_input("Save in folder", str(config.EXPORTS_DIR), help="A short path such as C:\\PBI works best, because Windows limits long paths.")
        modes = {"auto": "Automatic (recommended)", "embedded": "Inside the report, opens on any PC", "linked": "Linked CSV file, can be refreshed"}
        mode = b.selectbox("Where should the data live?", list(modes), format_func=modes.get)
        target = Path(base.strip() or config.EXPORTS_DIR).expanduser() / name
        exists = target.exists() and any(target.iterdir())
        ours = exists and any(target.glob("*.pbip"))
        overwrite = False
        x = s.last_export
        done = bool(x and exists and x["folder"] == str(target) and x["spec"] == s.spec.model_dump())
        if exists and not ours:
            st.error(f"The folder {target} holds other files. Choose another folder or change the title.")
        elif done:
            st.caption("This version is already in the folder.")
        elif exists:
            st.warning(f"A project already exists in {target}. Changes you made there in Power BI Desktop would be lost.")
            overwrite = st.checkbox("Yes, replace the existing project")
        if len(str(target)) > 120:
            st.info("This folder path is long. If Power BI cannot open the project, choose a shorter folder such as C:\\PBI.")
        if not done and st.button("Generate Power BI project", type="primary", icon=":material/bolt:", disabled=bool(exists and not overwrite)):
            try:
                with st.spinner("Writing and checking the project…"):
                    _export(target, mode, overwrite)
                st.rerun()
            except ExportError as exc:
                st.error(str(exc))
            except OSError as exc:
                st.error(f"The folder could not be written: {exc.strerror or exc}. Choose another folder.")

    if x := s.last_export:
        if x["spec"] != s.spec.model_dump():
            st.warning("You changed the dashboard after this export. Generate it again to include the changes.")
        _result(x)
    if st.button("Back to preview", icon=":material/arrow_back:"):
        state.go(3)
        st.rerun()


def _result(x: dict) -> None:
    s = st.session_state
    st.success("The Power BI project files were created and passed the file checks. Open the project in Power BI Desktop to finish: "
               "only Power BI itself can confirm that the report works.")
    st.caption("Saved in:")
    st.code(x["folder"], language=None)
    a, b = st.columns(2)
    a.download_button("Download everything (ZIP)", x["zip"], f"{x['name']}.zip", "application/zip", type="primary", icon=":material/download:", width="stretch")
    if hasattr(os, "startfile"):  # Windows only
        if b.button("Open in Power BI Desktop", icon=":material/open_in_new:", width="stretch"):
            try:
                os.startfile(x["pbip"])  # the file this app just wrote
                st.toast("Power BI Desktop is starting. This can take a minute.")
            except OSError:
                st.error("Windows could not open the file. Is Power BI Desktop installed?")
    with st.container(border=True, key="card-how"):
        st.markdown(f"""**How to open it**
1. If you downloaded the ZIP, right-click it and choose **Extract All** first.
2. Double-click **{x['name']}.pbip**. Power BI Desktop opens.
3. Click **Refresh now** in the yellow bar at the top. The visuals fill in after a few seconds.
4. To get one single file, use **File > Save as** and choose **Power BI file (\\*.pbix)**.""")
        if x["linked"]:
            st.info("This project reads its data from data\\prepared_data.csv. If you move the folder, open Home > Transform data > Edit parameters and correct DataFile.")
    st.markdown("**Single files**")
    items = list(x["extra"].items())
    for c, (f, content) in zip(st.columns(len(items)), items):
        mime = EXCEL if f.endswith("xlsx") else "text/html" if f.endswith("html") else "text/plain"
        c.download_button(f, content, f, mime, width="stretch", key=f"dl-{f}")
    with st.expander("Checks that ran"):
        c = x["checks"]
        st.write({k: v for k, v in c.items() if k not in ("errors", "ok")})
        for w in c.get("warnings", []):
            st.caption(w)
    _publish(x)


def _publish(x: dict) -> None:
    s = st.session_state
    with st.expander("Publish to the Power BI service (optional)"):
        st.write("Not needed to use the report on your PC. This uploads the report **and its data** to a workspace of your organisation.")
        tok = publisher.token()
        if not tok:
            st.info("Off. It needs a Fabric access token in POWERBI_ACCESS_TOKEN; see README. You can also publish from Power BI Desktop with Home > Publish.")
            return
        client = publisher.FabricClient(tok)
        try:
            if st.button("Find workspaces I may publish to"):
                s.workspaces = client.workspaces()
            if (ws := s.get("workspaces")) is None:
                return
            if not ws:
                st.warning("Your account has no workspace in which it may create content.")
                return
            pick = st.selectbox("Workspace", ws, format_func=lambda w: w["name"])
            ok = st.checkbox(f"I am allowed to upload this data to '{pick['name']}'")
            if st.button("Publish", type="primary", disabled=not ok):
                with st.spinner("Publishing…"):
                    url = client.publish(Path(x["folder"]), x["name"], pick["id"])
                st.success("Uploaded. Open the semantic model in the workspace and click Refresh now once, so the data loads.")
                st.link_button("Open the report", url)
        except publisher.PublishError as exc:
            st.error(str(exc))
