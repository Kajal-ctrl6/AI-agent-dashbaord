"""Write a complete Power BI project (.pbip) to disk and package it with its companion files."""
from __future__ import annotations

import csv
import json
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from dashboard.specification import DashboardSpec
from powerbi import model_generator, theme_generator, validator
from powerbi.dax_generator import dax_file
from powerbi.report_generator import BASE_THEME, ReportBuilder

_BASE_THEME_FILE = Path(__file__).parent / "base" / f"{BASE_THEME}.json"
_S = "https://developer.microsoft.com/json-schemas/fabric/"


class ExportError(Exception):
    """The project could not be produced; the message says why."""


@dataclass
class ExportResult:
    folder: Path
    pbip: Path
    validation: dict
    linked_csv: Path | None


def safe_file_name(title: str) -> str:
    """Short on purpose: Windows limits full paths to 260 characters."""
    s = re.sub(r"[^\w\- ]+", "", title, flags=re.ASCII).strip()
    return re.sub(r"\s+", " ", s)[:32].strip() or "Dashboard"


def _write(path: Path, content: str | dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = content if isinstance(content, str) else json.dumps(content, indent=2, ensure_ascii=False)
    # Power BI Desktop writes UTF-8 without BOM and Windows line endings.
    path.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))


def write_prepared_csv(df: pd.DataFrame, types: dict[str, str], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    model_generator.cell_text(df, types).to_csv(path, index=False, encoding="utf-8-sig", quoting=csv.QUOTE_MINIMAL)


def export_project(spec: DashboardSpec, df: pd.DataFrame, types: dict[str, str], table: str, target: Path,
                   *, data_mode: str = "auto", overwrite: bool = False) -> ExportResult:
    """Create the project folder at `target`.

    data_mode: 'embedded' stores the prepared data in the model (opens on any PC), 'linked'
    reads the prepared CSV from disk (refreshable), 'auto' embeds unless the data is large.
    The folder is built and validated in a temporary place first, so a failed export never
    damages an earlier one.
    """
    target = Path(target)
    if target.exists() and any(target.iterdir()) and not overwrite:
        raise ExportError(f"'{target.name}' already exists. Confirm that it may be replaced.")
    if not (spec.measures or spec.charts):
        raise ExportError("The plan is empty. Add at least one KPI or chart.")
    problems = validator.validate_measures(spec, table, types)
    if problems:
        raise ExportError("Fix these measures first: " + "; ".join(f"{n}: {' '.join(p)}" for n, p in problems.items()))
    if data_mode == "auto":
        data_mode = "embedded" if model_generator.fits_embedded(df, types) else "linked"

    name = safe_file_name(spec.title)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".build-") as tmp:
        root = Path(tmp) / "p"
        final_csv = target / "data" / "prepared_data.csv" if data_mode == "linked" else None
        if final_csv:
            write_prepared_csv(df, types, root / "data" / "prepared_data.csv")
        _write_files(root, name, spec, df, types, table, str(final_csv.resolve()) if final_csv else None)
        result = validator.validate_project(root, spec, table, types)
        if not result["ok"]:
            raise ExportError("The generated files did not pass validation: " + " | ".join(result["errors"][:5]))
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(root), str(target))
    return ExportResult(target, target / f"{name}.pbip", result, final_csv)


def _write_files(root: Path, name: str, spec: DashboardSpec, df: pd.DataFrame, types: dict[str, str], table: str,
                 linked_csv: str | None) -> None:
    rep, sem = root / f"{name}.Report", root / f"{name}.SemanticModel"
    _write(root / f"{name}.pbip", {
        "$schema": _S + "pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
        "artifacts": [{"report": {"path": f"{name}.Report"}}], "settings": {"enableAutoRecovery": True}})
    _write(root / ".gitignore", "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")

    for folder, kind in ((rep, "Report"), (sem, "SemanticModel")):
        _write(folder / ".platform", {
            "$schema": _S + "gitIntegration/platformProperties/2.0.0/schema.json",
            "metadata": {"type": kind, "displayName": name},
            "config": {"version": "2.0", "logicalId": model_generator.tag(name, kind)}})

    _write(sem / "definition.pbism", {
        "$schema": _S + "item/semanticModel/definitionProperties/1.0.0/schema.json", "version": "4.2", "settings": {}})
    for rel, text in model_generator.build_model(spec, df, types, table, linked_csv).items():
        _write(sem / "definition" / rel, text)

    _write(rep / "definition.pbir", {
        "$schema": _S + "item/report/definitionProperties/2.0.0/schema.json", "version": "4.0",
        "datasetReference": {"byPath": {"path": f"../{name}.SemanticModel"}}})
    for rel, doc in ReportBuilder(spec, types, table).build().items():
        _write(rep / "definition" / rel, doc)
    static = rep / "StaticResources"
    _write(static / "SharedResources" / "BaseThemes" / f"{BASE_THEME}.json", _BASE_THEME_FILE.read_text("utf-8"))
    _write(static / "RegisteredResources" / f"{theme_generator.theme_name(spec.theme)}.json",
           theme_generator.build_theme(spec.theme))


HOW_TO_OPEN = """HOW TO OPEN THIS REPORT IN POWER BI DESKTOP

1. Right-click the ZIP file and choose "Extract All". Do not open it from inside the ZIP.
   Use a short folder such as C:\\PBI, because Windows limits very long paths.
2. Open the extracted folder and double-click:  {pbip}
   (Or in Power BI Desktop: File > Open > Browse, then pick that file.)
3. Power BI shows a yellow bar saying the data is not loaded yet. Click "Refresh now".
   If there is no yellow bar, click Home > Refresh. The visuals fill in after a few seconds.
4. Everything can be edited: click a visual and use the Visualizations pane.
5. To keep a single file, use File > Save as and choose Power BI file (*.pbix).
{linked}
If Power BI says it cannot open the file, update Power BI Desktop (November 2025 or newer).
"""

_LINKED = """
THIS PROJECT READS ITS DATA FROM A FILE
The data was too large to store inside the report, or you chose the linked option. If you
move the folder: Home > Transform data > Edit parameters, and set DataFile to the full path
of data\\prepared_data.csv on your PC. Then click Refresh.
"""


def zip_project(result: ExportResult, extra: dict[str, bytes] | None = None) -> bytes:
    """ZIP the project with the DAX file, the specification and the opening instructions."""
    import io
    buf = io.BytesIO()
    name = result.pbip.stem
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(result.folder.rglob("*")):
            if p.is_file():
                z.write(p, f"{name}/{p.relative_to(result.folder).as_posix()}")
        z.writestr(f"{name}/HOW TO OPEN.txt", HOW_TO_OPEN.format(
            pbip=result.pbip.name, linked=_LINKED if result.linked_csv else "").replace("\n", "\r\n"))
        for fname, content in (extra or {}).items():
            z.writestr(f"{name}/{fname}", content)
    return buf.getvalue()


def companion_files(spec: DashboardSpec, table: str, types: dict[str, str]) -> dict[str, bytes]:
    return {"DAX measures.dax": dax_file(spec, table, types).encode("utf-8"),
            "dashboard specification.json": spec.model_dump_json(indent=2).encode("utf-8")}
