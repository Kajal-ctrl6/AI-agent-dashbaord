"""Shapes the AI must answer in. OpenAI's strict mode rejects anything that does not fit.

A draft is a request, not a decision: draft_builder checks every column and turns the draft
into a DashboardSpec. The offline engine produces the same drafts, so both share all checks.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from dashboard.specification import (Aggregation, ChartType, DateGrain, MeasureKind, SlicerMode, Template)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftFilter(_Strict):
    column: str
    date_part: Literal["date", "year", "quarter", "month"] | None
    operator: Literal["in", "not_in", "gte", "lte", "between"]
    values: list[str]


class DraftKpi(_Strict):
    name: str
    kind: MeasureKind
    aggregation: Aggregation | None
    column: str | None
    column2: str | None
    filter_column: str | None
    filter_value: str | None
    measure_a: str | None
    measure_b: str | None
    format: Literal["number", "integer", "currency", "percent"]
    custom_dax: str | None
    explanation: str
    show_card: bool


class DraftChart(_Strict):
    title: str
    chart_type: ChartType
    dimension: str | None
    date_grain: DateGrain | None
    measures: list[str]
    series: str | None
    columns: list[str]
    top_n: int | None
    sort: Literal["value_desc", "value_asc", "category"]
    filters: list[DraftFilter]
    width: Literal["half", "full"]
    reason: str


class DraftSlicer(_Strict):
    column: str
    date_part: Literal["date", "year", "quarter", "month"] | None
    mode: SlicerMode
    default_values: list[str]


class DraftTheme(_Strict):
    preset: Literal["Dark Emerald", "Light Emerald", "Dark Blue", "Light Blue", "Dark Purple", "Dark Amber", "Custom"]
    accent: str | None
    background: str | None
    mode: Literal["dark", "light"]


class DraftLayout(_Strict):
    template: Template
    slicer_position: Literal["top", "left"]
    compact_kpis: bool
    detail_table: bool
    detail_columns: list[str]


class DraftProblem(_Strict):
    request: str
    reason: str
    alternative: str


class DashboardDraft(_Strict):
    title: str
    subtitle: str
    domain: str
    date_column: str | None
    kpis: list[DraftKpi]
    charts: list[DraftChart]
    slicers: list[DraftSlicer]
    filters: list[DraftFilter]
    theme: DraftTheme
    layout: DraftLayout
    problems: list[DraftProblem]
    questions: list[str]


class EditOperation(_Strict):
    """One change to an existing dashboard. Only these operations exist."""
    op: Literal["add_kpi", "remove_kpi", "rename_kpi", "add_chart", "remove_chart", "update_chart", "move_chart",
                "add_slicer", "remove_slicer", "update_slicer", "add_filter", "clear_filters", "set_theme",
                "set_layout", "set_title"]
    target: str | None  # chart title, KPI name or slicer column being changed
    kpi: DraftKpi | None
    chart: DraftChart | None
    chart_type: ChartType | None
    top_n: int | None
    sort: Literal["value_desc", "value_asc", "category"] | None
    width: Literal["half", "full"] | None
    position: Literal["first", "last", "up", "down"] | None
    slicer: DraftSlicer | None
    filter: DraftFilter | None
    theme: DraftTheme | None
    template: Template | None
    slicer_position: Literal["top", "left"] | None
    compact_kpis: bool | None
    detail_table: bool | None
    title: str | None
    subtitle: str | None


class EditPlan(_Strict):
    operations: list[EditOperation]
    reply: str
    problems: list[DraftProblem]
    questions: list[str]


class ColumnMeaning(_Strict):
    column: str
    meaning: str
    role: Literal["metric", "date", "dimension", "identifier", "text"]


class DatasetInsight(_Strict):
    domain: str
    summary: str
    columns: list[ColumnMeaning]
    quality_notes: list[str]


def kpi(name: str, kind: str = "aggregate", **kw) -> DraftKpi:
    base = dict(aggregation=None, column=None, column2=None, filter_column=None, filter_value=None, measure_a=None,
                measure_b=None, format="number", custom_dax=None, explanation="", show_card=True)
    return DraftKpi(name=name, kind=kind, **{**base, **kw})


def chart(title: str, chart_type: str, **kw) -> DraftChart:
    base = dict(dimension=None, date_grain=None, measures=[], series=None, columns=[], top_n=None, sort="value_desc",
                filters=[], width="half", reason="")
    return DraftChart(title=title, chart_type=chart_type, **{**base, **kw})


def edit(op: str, **kw) -> EditOperation:
    base = {f: None for f in EditOperation.model_fields if f != "op"}
    return EditOperation(op=op, **{**base, **kw})
