"""Dashboard history on this computer.

One folder per project under data/projects:
  project.json   name, dates, KPIs, theme, export status (no data, no keys)
  spec.json      the current dashboard specification
  versions.json  earlier specifications, for undo
  source.json    how the upload was read: sheets, column names and types
  source/        an untouched copy of the uploaded file, so the project can be reopened
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, Field, ValidationError

import config
from dashboard.specification import DashboardSpec
from utils.data_cleaner import PreparedData, prepare
from utils.excel_reader import combine_sheets, read_table
from utils.helpers import new_project_id, now_text

MAX_VERSIONS = 30


class ProjectError(Exception):
    pass


class Source(BaseModel):
    """Everything needed to read the upload the same way again."""
    file_name: str
    sheets: list[str] = Field(default_factory=list)
    columns: list[dict] = Field(default_factory=list)  # original, name, type, keep
    remove_duplicates: bool = False
    date_order: str | None = None


class ProjectMeta(BaseModel):
    id: str
    name: str
    dataset: str
    created: str
    updated: str
    rows: int = 0
    kpis: list[str] = Field(default_factory=list)
    n_charts: int = 0
    theme: str = ""
    layout: str = ""
    export_status: str = "Not exported"
    exported: str = ""


class Version(BaseModel):
    when: str
    note: str
    spec: DashboardSpec


@dataclass
class Project:
    meta: ProjectMeta
    spec: DashboardSpec
    source: Source
    data: PreparedData
    versions: list[Version]


def _dir(pid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{5,60}", pid):
        raise ProjectError("This is not a valid project.")
    return config.PROJECTS_DIR / pid


def _write(path: Path, text: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def load_raw(source: Source, data: bytes) -> pd.DataFrame:
    if len(source.sheets) > 1:
        return combine_sheets({s: read_table(source.file_name, data, s) for s in source.sheets})[0]
    return read_table(source.file_name, data, source.sheets[0] if source.sheets else None)


def prepare_source(source: Source, raw: pd.DataFrame) -> PreparedData:
    return prepare(raw, pd.DataFrame(source.columns), source.file_name, table_name=Path(source.file_name).stem,
                   remove_duplicates=source.remove_duplicates, date_order=source.date_order)


def create(spec: DashboardSpec, source: Source, file_bytes: bytes, rows: int, note: str = "First version") -> str:
    config.ensure_dirs()
    pid, i = new_project_id(spec.title), 2
    while _dir(pid).exists():
        pid = f"{pid[:55]}-{i}"
        i += 1
    d = _dir(pid)
    (d / "source").mkdir(parents=True)
    (d / "source" / f"upload{Path(source.file_name).suffix.lower()}").write_bytes(file_bytes)
    _write(d / "source.json", source.model_dump_json(indent=1))
    now = now_text()
    _write(d / "project.json", ProjectMeta(id=pid, name=spec.title, dataset=source.file_name, created=now, updated=now, rows=rows).model_dump_json(indent=1))
    save(pid, spec, note)
    return pid


def versions(pid: str) -> list[Version]:
    return _versions(_dir(pid))


def _versions(d: Path) -> list[Version]:
    f = d / "versions.json"
    if not f.exists():
        return []
    try:
        return [Version.model_validate(v) for v in json.loads(f.read_text("utf-8"))]
    except (ValueError, ValidationError):
        return []


def save(pid: str, spec: DashboardSpec, note: str = "Edited") -> None:
    """Store the current specification and add it to the version history when it changed."""
    d = _dir(pid)
    meta = _meta(d)
    if meta is None:
        raise ProjectError("This project no longer exists.")
    versions = _versions(d)
    if not versions or versions[-1].spec.model_dump() != spec.model_dump():
        versions = (versions + [Version(when=now_text(), note=note[:200], spec=spec)])[-MAX_VERSIONS:]
        _write(d / "versions.json", json.dumps([v.model_dump() for v in versions], ensure_ascii=False))
        if meta.export_status == "Exported":
            meta.export_status = "Changed since export"
    _write(d / "spec.json", spec.model_dump_json(indent=1))
    meta.name, meta.updated, meta.kpis = spec.title, now_text(), [m.name for m in spec.kpis]
    meta.n_charts, meta.theme, meta.layout = len(spec.charts), spec.theme.name, spec.layout.template
    _write(d / "project.json", meta.model_dump_json(indent=1))


def mark_exported(pid: str) -> None:
    d = _dir(pid)
    if meta := _meta(d):
        meta.export_status, meta.exported = "Exported", now_text()
        _write(d / "project.json", meta.model_dump_json(indent=1))


def _meta(d: Path) -> ProjectMeta | None:
    try:
        return ProjectMeta.model_validate_json((d / "project.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None


def list_projects() -> list[ProjectMeta]:
    if not config.PROJECTS_DIR.exists():
        return []
    found = [m for d in config.PROJECTS_DIR.iterdir() if d.is_dir() and (m := _meta(d))]
    return sorted(found, key=lambda m: m.updated, reverse=True)


def source_bytes(pid: str) -> bytes:
    f = next((_dir(pid) / "source").glob("upload.*"), None)
    if not f:
        raise ProjectError("The uploaded file of this project is missing.")
    return f.read_bytes()


def load(pid: str) -> Project:
    d = _dir(pid)
    meta = _meta(d)
    try:
        spec = DashboardSpec.model_validate_json((d / "spec.json").read_text("utf-8"))
        source = Source.model_validate_json((d / "source.json").read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise ProjectError("This project is damaged and cannot be opened.") from exc
    if not meta:
        raise ProjectError("This project is damaged and cannot be opened.")
    data = prepare_source(source, load_raw(source, source_bytes(pid)))
    return Project(meta, spec, source, data, _versions(d))


def delete(pid: str) -> None:
    d = _dir(pid)
    if d.is_dir():
        shutil.rmtree(d)
