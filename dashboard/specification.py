"""The dashboard specification: the one structure every part of the app shares.

The AI (or the offline engine) proposes a specification, the user edits it, and the preview
and the Power BI generator only ever read it. Nothing else travels between the modules, so
an invalid idea is caught here and not inside Power BI Desktop.
"""
from __future__ import annotations

import re
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator

DataType = Literal["text", "category", "integer", "decimal", "date", "boolean"]
Aggregation = Literal["SUM", "AVERAGE", "MIN", "MAX", "MEDIAN", "COUNT", "DISTINCTCOUNT"]
MeasureKind = Literal["aggregate", "row_count", "ratio", "difference", "sum_product",
                      "yoy_growth", "mom_growth", "ytd", "custom"]
ChartType = Literal["bar", "stacked_bar", "column", "stacked_column", "line", "area", "pie", "donut",
                    "scatter", "table", "matrix", "gauge", "combo"]
DateGrain = Literal["day", "month", "quarter", "year", "month_name"]
SlicerMode = Literal["multi", "single", "range"]
Template = Literal["executive", "sales", "financial", "marketing", "hr", "operations", "inventory",
                   "customer", "custom"]

CHART_LABELS: dict[str, str] = {
    "bar": "Horizontal bar chart", "stacked_bar": "Stacked horizontal bar chart",
    "column": "Column chart", "stacked_column": "Stacked column chart", "line": "Line chart",
    "area": "Area chart", "pie": "Pie chart", "donut": "Donut chart", "scatter": "Scatter chart",
    "table": "Table", "matrix": "Matrix", "gauge": "Gauge", "combo": "Combo chart (columns + line)",
}
GRAIN_LABELS = {"day": "Day", "month": "Month", "quarter": "Quarter", "year": "Year",
                "month_name": "Month name (Jan–Dec)"}
TEMPLATE_LABELS = {
    "executive": "Executive", "sales": "Sales", "financial": "Financial", "marketing": "Marketing",
    "hr": "HR", "operations": "Operations", "inventory": "Inventory",
    "customer": "Customer analytics", "custom": "Custom",
}


def new_id() -> str:
    """20 hex characters, the same shape Power BI uses for its own object names."""
    return uuid.uuid4().hex[:20]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class MeasureSpec(_Model):
    name: str = Field(min_length=1, max_length=80)
    kind: MeasureKind = "aggregate"
    aggregation: Aggregation | None = None
    column: str | None = None
    column2: str | None = None
    filter_column: str | None = None
    filter_value: str | None = None
    measure_a: str | None = None  # numerator / first / base measure
    measure_b: str | None = None  # denominator / subtracted measure
    format: Literal["number", "integer", "currency", "percent"] = "number"
    custom_dax: str | None = None  # set when the user (or AI) wrote the DAX by hand
    explanation: str = ""
    show_card: bool = True  # False: used by charts only

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = re.sub(r"[\[\]\r\n\t]+", " ", v)
        v = re.sub(r"\s+", " ", v).strip()
        if not v:
            raise ValueError("A measure needs a name.")
        return v


class ChartSpec(_Model):
    id: str = Field(default_factory=new_id)
    title: str
    chart_type: ChartType
    dimension: str | None = None  # column shown on the category axis (rows for a matrix)
    date_grain: DateGrain | None = None  # only for date columns
    measures: list[str] = Field(default_factory=list)
    series: str | None = None  # column that splits the chart (legend / matrix columns)
    columns: list[str] = Field(default_factory=list)  # plain columns, for detail tables
    top_n: int | None = Field(default=None, ge=1, le=100)
    sort: Literal["value_desc", "value_asc", "category"] = "value_desc"
    filters: list["FilterSpec"] = Field(default_factory=list)
    width: Literal["half", "full"] = "half"
    reason: str = ""


class FilterSpec(_Model):
    column: str
    date_part: Literal["date", "year", "quarter", "month"] | None = None
    operator: Literal["in", "not_in", "gte", "lte", "between"] = "in"
    values: list[str] = Field(default_factory=list)


class SlicerSpec(_Model):
    id: str = Field(default_factory=new_id)
    column: str
    date_part: Literal["date", "year", "quarter", "month"] | None = None
    mode: SlicerMode = "multi"
    default_values: list[str] = Field(default_factory=list)

    @property
    def label(self) -> str:
        if self.date_part and self.date_part != "date":
            return self.date_part.capitalize()
        return self.column.replace("_", " ")


class ThemeSpec(_Model):
    name: str = "Dark Emerald"
    mode: Literal["dark", "light"] = "dark"
    background: str = "#050807"
    card: str = "#101C17"
    accent: str = "#00D995"
    accent2: str = "#00A86B"
    text: str = "#F4F7F5"
    muted: str = "#9AA9A1"
    border: str = "#1E3329"
    palette: list[str] = Field(default_factory=lambda: list(THEMES_PALETTES["Dark Emerald"]))

    @field_validator("background", "card", "accent", "accent2", "text", "muted", "border")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
            raise ValueError("Colours must look like #00D995.")
        return v.upper()


class LayoutSpec(_Model):
    template: Template = "executive"
    slicer_position: Literal["top", "left"] = "top"
    compact_kpis: bool = False
    detail_table: bool = True
    detail_columns: list[str] = Field(default_factory=list)


class DashboardSpec(_Model):
    title: str = "Dashboard"
    subtitle: str = ""
    domain: str = "general"
    date_column: str | None = None  # the column that drives the Calendar table
    currency_symbol: str = ""
    theme: ThemeSpec = Field(default_factory=ThemeSpec)
    measures: list[MeasureSpec] = Field(default_factory=list)
    _renamed: dict[str, str] = PrivateAttr(default_factory=dict)  # requested KPI name -> name used
    charts: list[ChartSpec] = Field(default_factory=list)
    slicers: list[SlicerSpec] = Field(default_factory=list)
    filters: list[FilterSpec] = Field(default_factory=list)  # page level
    layout: LayoutSpec = Field(default_factory=LayoutSpec)

    @property
    def kpis(self) -> list[MeasureSpec]:
        return [m for m in self.measures if m.show_card]

    def measure(self, name: str | None) -> MeasureSpec | None:
        if not name:
            return None
        return next((m for m in self.measures if m.name.lower() == name.lower()), None)

    def chart(self, chart_id: str) -> ChartSpec | None:
        return next((c for c in self.charts if c.id == chart_id), None)


class Issue(BaseModel):
    """Something the user should know: a request that could not be met, or an assumption."""
    level: Literal["error", "warning", "info", "question"]
    message: str
    suggestion: str = ""
    phrase: str | None = None  # for questions: the words that were unclear
    options: list[str] = Field(default_factory=list)  # for questions: columns to pick from


# Each order was checked for colour-blind separation between neighbours and contrast on its card.
THEMES_PALETTES: dict[str, list[str]] = {
    "Dark Emerald": ["#00D995", "#E76624", "#338CED", "#D28E05", "#E24D8B", "#0AAC23", "#9887EF", "#EB6263"],
    "Light Emerald": ["#00875A", "#257DE0", "#F47230", "#00B894", "#F2A600", "#EE7FAC", "#6A4CE2", "#EC4647"],
    "Dark Blue": ["#4C9BFF", "#E76624", "#00A888", "#D28E05", "#E24D8B", "#0AAC23", "#9887EF", "#EB6263"],
    "Light Blue": ["#1F6FEB", "#F47230", "#00B894", "#F2A600", "#EE7FAC", "#008A17", "#6A4CE2", "#EC4647"],
    "Dark Purple": ["#A78BFA", "#E76624", "#338CED", "#0AAC23", "#E24D8B", "#D28E05", "#00A888", "#EB6263"],
    "Dark Amber": ["#F5A524", "#338CED", "#E76624", "#00A888", "#EB6263", "#9887EF", "#E24D8B", "#0AAC23"],
}

THEMES: dict[str, ThemeSpec] = {
    "Dark Emerald": ThemeSpec(),
    "Light Emerald": ThemeSpec(name="Light Emerald", mode="light", background="#F3F7F5", card="#FFFFFF",
                               accent="#00875A", accent2="#00A86B", text="#10201A", muted="#5B6B63",
                               border="#D5E2DB", palette=THEMES_PALETTES["Light Emerald"]),
    "Dark Blue": ThemeSpec(name="Dark Blue", background="#070B14", card="#111A2B", accent="#4C9BFF",
                           accent2="#2F6FCC", text="#F2F6FC", muted="#98A6BD", border="#22304A",
                           palette=THEMES_PALETTES["Dark Blue"]),
    "Light Blue": ThemeSpec(name="Light Blue", mode="light", background="#F3F6FB", card="#FFFFFF",
                            accent="#1F6FEB", accent2="#1557BD", text="#111C2E", muted="#5A6880",
                            border="#D6DFEC", palette=THEMES_PALETTES["Light Blue"]),
    "Dark Purple": ThemeSpec(name="Dark Purple", background="#0B0813", card="#1A1428", accent="#A78BFA",
                             accent2="#7C5CD6", text="#F6F3FC", muted="#A79FBC", border="#30264A",
                             palette=THEMES_PALETTES["Dark Purple"]),
    "Dark Amber": ThemeSpec(name="Dark Amber", background="#0C0905", card="#1D1710", accent="#F5A524",
                            accent2="#C47F10", text="#FBF7F0", muted="#B5A896", border="#3A2E1E",
                            palette=THEMES_PALETTES["Dark Amber"]),
}
