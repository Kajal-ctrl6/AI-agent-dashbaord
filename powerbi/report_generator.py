"""Write the report in Microsoft's PBIR format: pages, visuals, slicers and filters.

Each visual uses Power BI's own built-in chart types and field wells, so everything stays
editable in Power BI Desktop. The JSON is checked against Microsoft's published schemas by
powerbi.validator before anything is offered for download.
"""
from __future__ import annotations

import hashlib

from dashboard.layout_engine import Box, PageLayout, build_layout
from dashboard.specification import ChartSpec, DashboardSpec, FilterSpec, MeasureSpec, SlicerSpec
from powerbi.dax_generator import CALENDAR
from powerbi.theme_generator import theme_name

BASE = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/"
# November 2025 versions. Newer Power BI Desktop releases read them and upgrade them on save.
VISUAL_SCHEMA = BASE + "visualContainer/2.4.0/schema.json"
PAGE_SCHEMA = BASE + "page/2.0.0/schema.json"
REPORT_SCHEMA = BASE + "report/3.0.0/schema.json"
PAGES_SCHEMA = BASE + "pagesMetadata/1.0.0/schema.json"
VERSION_SCHEMA = BASE + "versionMetadata/1.0.0/schema.json"
BASE_THEME = "CY24SU06"

VISUAL_TYPES = {
    "bar": "clusteredBarChart", "stacked_bar": "barChart", "column": "clusteredColumnChart",
    "stacked_column": "columnChart", "line": "lineChart", "area": "areaChart", "pie": "pieChart",
    "donut": "donutChart", "scatter": "scatterChart", "table": "tableEx", "matrix": "pivotTable",
    "gauge": "gauge", "combo": "lineClusteredColumnComboChart",
}
GRAIN_COLUMNS = {"day": "Date", "month": "Month Start", "quarter": "Quarter Start", "year": "Year", "month_name": "Month"}
PART_COLUMNS = {"date": "Date", "year": "Year", "quarter": "Quarter", "month": "Month"}
CALENDAR_TYPES = {"Date": "date", "Month Start": "date", "Quarter Start": "date", "Year": "integer",
                  "Quarter": "text", "Month": "text"}


def stable_id(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:20]


# ---- small expression helpers ---------------------------------------------------------------

def lit(value: str) -> dict:
    return {"expr": {"Literal": {"Value": value}}}


def text(v: str) -> dict:
    return lit("'" + v.replace("'", "''") + "'")


def num(v: float) -> dict:
    return lit(f"{v:g}D")


def yes(v: bool) -> dict:
    return lit("true" if v else "false")


def color(hex_: str) -> dict:
    return {"solid": {"color": text(hex_)}}


def data_literal(value: str, dtype: str) -> dict:
    v = str(value)
    if dtype == "integer":
        out = f"{int(float(v))}L"
    elif dtype == "decimal":
        out = f"{float(v)!r}D"
    elif dtype == "boolean":
        out = "true" if v.strip().lower() in ("true", "1", "yes") else "false"
    elif dtype == "date":
        out = f"datetime'{v[:10]}T00:00:00'"
    else:
        out = "'" + v.replace("'", "''") + "'"
    return {"Literal": {"Value": out}}


class ReportBuilder:
    def __init__(self, spec: DashboardSpec, types: dict[str, str], table: str):
        self.spec, self.types, self.table = spec, types, table
        self.layout: PageLayout = build_layout(spec)
        self.page_id = stable_id("page", "main")

    # ---- fields ---------------------------------------------------------------------------

    def _resolve(self, column: str, grain: str | None = None, part: str | None = None) -> tuple[str, str, str]:
        """(table, column, type). The main date column always goes through the Calendar table."""
        if column == self.spec.date_column:
            c = GRAIN_COLUMNS[grain] if grain else PART_COLUMNS[part or "date"]
            return CALENDAR, c, CALENDAR_TYPES[c]
        return self.table, column, self.types[column]

    @staticmethod
    def _col(entity: str, prop: str, source: str | None = None) -> dict:
        ref = {"Source": source} if source else {"Entity": entity}
        return {"Column": {"Expression": {"SourceRef": ref}, "Property": prop}}

    def _measure(self, name: str, source: str | None = None) -> dict:
        ref = {"Source": source} if source else {"Entity": self.table}
        return {"Measure": {"Expression": {"SourceRef": ref}, "Property": name}}

    def _proj_col(self, column: str, grain: str | None = None, part: str | None = None, label: str | None = None) -> dict:
        e, c, _ = self._resolve(column, grain, part)
        out = {"field": self._col(e, c), "queryRef": f"{e}.{c}", "nativeQueryRef": c}
        if label and label != c:
            out["displayName"] = label
        return out

    def _proj_measure(self, name: str) -> dict:
        return {"field": self._measure(name), "queryRef": f"{self.table}.{name}", "nativeQueryRef": name}

    # ---- filters --------------------------------------------------------------------------

    def _condition(self, f: FilterSpec, alias: str) -> tuple[str, str, list[dict]]:
        e, c, t = self._resolve(f.column, part=f.date_part)
        col = self._col(e, c, alias)

        def cmp(kind: int, v: str) -> dict:
            return {"Comparison": {"ComparisonKind": kind, "Left": col, "Right": data_literal(v, t)}}

        if f.operator in ("in", "not_in"):
            cond = {"In": {"Expressions": [col], "Values": [[data_literal(v, t)] for v in f.values]}}
            conds = [cond if f.operator == "in" else {"Not": {"Expression": cond}}]
        elif f.operator == "gte":
            conds = [cmp(2, f.values[0])]
        elif f.operator == "lte":
            conds = [cmp(4, f.values[0])]
        else:
            conds = [{"And": {"Left": cmp(2, f.values[0]), "Right": cmp(4, f.values[1])}}]
        return e, c, conds

    def _filter_def(self, f: FilterSpec) -> dict:
        alias = "t"
        e, _, conds = self._condition(f, alias)
        return {"Version": 2, "From": [{"Name": alias, "Entity": e, "Type": 0}],
                "Where": [{"Condition": c} for c in conds]}

    def filter_container(self, f: FilterSpec, *scope: str) -> dict:
        e, c, _ = self._resolve(f.column, part=f.date_part)
        return {"name": stable_id("filter", *scope, f.column, f.date_part or "", f.operator),
                "field": self._col(e, c),
                "type": "Categorical" if f.operator in ("in", "not_in") else "Advanced",
                "filter": self._filter_def(f), "howCreated": "User"}

    def _top_n(self, chart: ChartSpec) -> dict:
        e, c, _ = self._resolve(chart.dimension, chart.date_grain)
        sub = {"Version": 2, "From": [{"Name": "t", "Entity": self.table, "Type": 0}],
               "Select": [{"Column": self._col(e, c, "t")["Column"], "Name": "field"}],
               "OrderBy": [{"Direction": 1 if chart.sort == "value_asc" else 2,
                            "Expression": self._measure(chart.measures[0], "t")}],
               "Top": chart.top_n}
        return {"name": stable_id("topn", chart.id), "field": self._col(e, c), "type": "TopN",
                "filter": {"Version": 2,
                           "From": [{"Name": "subquery", "Expression": {"Subquery": {"Query": sub}}, "Type": 2},
                                    {"Name": "t", "Entity": e, "Type": 0}],
                           "Where": [{"Condition": {"In": {"Expressions": [self._col(e, c, "t")],
                                                           "Table": {"SourceRef": {"Source": "subquery"}}}}}]},
                "howCreated": "User"}

    # ---- visuals --------------------------------------------------------------------------

    def _container(self, name: str, box: Box, z: int, visual: dict, filters: list[dict] | None = None) -> dict:
        out = {"$schema": VISUAL_SCHEMA, "name": name,
               "position": {"x": box.x, "y": box.y, "z": z * 1000, "height": box.h, "width": box.w, "tabOrder": z * 1000},
               "visual": visual}
        if filters:
            out["filterConfig"] = {"filters": filters}
        return out

    def title_visual(self, box: Box, z: int) -> dict:
        t = self.spec.theme
        paragraphs = [{"textRuns": [{"value": self.spec.title, "textStyle": {
            "fontFamily": "Segoe UI Semibold", "fontSize": "20pt", "color": t.text}}]}]
        if self.spec.subtitle:
            paragraphs.append({"textRuns": [{"value": self.spec.subtitle, "textStyle": {
                "fontFamily": "Segoe UI", "fontSize": "10pt", "color": t.muted}}]})
        return self._container(stable_id("title"), box, z, {
            "visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
            "drillFilterOtherVisuals": True})

    def kpi_visual(self, m: MeasureSpec, box: Box, z: int) -> dict:
        t, compact = self.spec.theme, self.spec.layout.compact_kpis
        d = {"id": "default"}
        # Counts in full (5,515); large amounts shortened with two decimals (6.87M).
        units = {"integer": {"labelDisplayUnits": num(1)}, "percent": {}}.get(m.format, {"labelPrecision": lit("2L")})
        return self._container(stable_id("kpi", m.name), box, z, {
            "visualType": "cardVisual",
            "query": {"queryState": {"Data": {"projections": [self._proj_measure(m.name)]}}},
            "objects": {
                "outline": [{"properties": {"show": yes(False)}, "selector": d}],
                "fillCustom": [{"properties": {"show": yes(False)}, "selector": d}],
                "label": [{"properties": {"show": yes(True), "fontColor": color(t.muted), "fontSize": num(9 if compact else 10),
                                          "position": text("aboveValue"), "horizontalAlignment": text("left")}, "selector": d}],
                "value": [{"properties": {"fontColor": color(t.accent), "fontSize": num(18 if compact else 24),
                                          "fontFamily": text("Segoe UI Semibold"),
                                          "horizontalAlignment": text("left"), **units}, "selector": d}],
            },
            "visualContainerObjects": {"title": [{"properties": {"show": yes(False)}}]},
            "drillFilterOtherVisuals": True})

    def slicer_visual(self, s: SlicerSpec, box: Box, z: int) -> dict:
        e, c, dtype = self._resolve(s.column, part=s.date_part)
        range_ok = dtype in ("date", "integer", "decimal")
        mode = "Between" if s.mode == "range" and range_ok else "Dropdown"
        objects: dict = {
            "data": [{"properties": {"mode": text(mode)}}],
            "header": [{"properties": {"show": yes(True), "text": text(s.label)}}],
        }
        if mode == "Dropdown":
            single = s.mode == "single"
            objects["selection"] = [{"properties": {"singleSelect": yes(single), "strictSingleSelect": yes(single and bool(s.default_values)),
                                                    **({} if single else {"selectAllCheckboxEnabled": yes(True)})}}]
        if s.default_values:
            op = "between" if mode == "Between" else "in"
            values = s.default_values[:2] if op == "between" else (s.default_values[:1] if s.mode == "single" else s.default_values)
            if op == "in" or len(values) == 2:
                f = FilterSpec(column=s.column, date_part=s.date_part, operator=op, values=values)
                objects["general"] = [{"properties": {"filter": {"filter": self._filter_def(f)}}}]
        proj = self._proj_col(s.column, part=s.date_part)
        proj["active"] = True
        return self._container(stable_id("slicer", s.id), box, z, {
            "visualType": "slicer", "query": {"queryState": {"Values": {"projections": [proj]}}},
            "objects": objects, "drillFilterOtherVisuals": True})

    def chart_visual(self, ch: ChartSpec, box: Box, z: int) -> dict:
        kind, vtype = ch.chart_type, VISUAL_TYPES[ch.chart_type]
        measures = [self._proj_measure(n) for n in ch.measures]
        state: dict = {}
        objects: dict = {}
        sort: list[dict] = []
        dim = None
        if ch.dimension:
            dim = self._proj_col(ch.dimension, ch.date_grain)
            dim["active"] = True
        series = self._proj_col(ch.series) if ch.series else None

        if kind == "table":
            cols = [self._proj_col(c, part="date", label=c) for c in ch.columns]
            lead = [dim] if dim and not ch.columns else []
            state["Values"] = {"projections": [{k: v for k, v in p.items() if k != "active"} for p in lead + cols + measures]}
        elif kind == "matrix":
            state["Rows"] = {"projections": [dim]}
            if series:
                state["Columns"] = {"projections": [{**series, "active": True}]}
            state["Values"] = {"projections": measures}
        elif kind == "gauge":
            state["Y"] = {"projections": measures[:1]}
            if len(measures) > 1:
                state["TargetValue"] = {"projections": measures[1:2]}
        elif kind == "scatter":
            state.update({"Category": {"projections": [dim]}, "X": {"projections": measures[:1]}, "Y": {"projections": measures[1:2]}})
            if len(measures) > 2:
                state["Size"] = {"projections": measures[2:3]}
            if series:
                state["Series"] = {"projections": [series]}
            objects["categoryAxis"] = [{"properties": {"showAxisTitle": yes(True)}}]
            objects["valueAxis"] = [{"properties": {"showAxisTitle": yes(True)}}]
        elif kind == "combo":
            state.update({"Category": {"projections": [dim]}, "Y": {"projections": measures[:1]}, "Y2": {"projections": measures[1:]}})
        else:
            state["Category"] = {"projections": [dim]}
            if series:
                state["Series"] = {"projections": [series]}
            state["Y"] = {"projections": measures}

        time_axis = ch.dimension == self.spec.date_column and ch.dimension is not None
        cartesian = kind in ("bar", "stacked_bar", "column", "stacked_column", "line", "area", "combo")
        if dim and (cartesian or kind in ("pie", "donut", "matrix", "table")):
            by_value = not time_axis and ch.sort != "category" and ch.measures and kind != "matrix"
            field = self._measure(ch.measures[0]) if by_value else dim["field"]
            direction = "Descending" if by_value and ch.sort == "value_desc" else "Ascending"
            sort = [{"field": field, "direction": direction}]
        elif kind == "table" and ch.columns and self.spec.date_column in ch.columns:
            sort = [{"field": self._col(CALENDAR, "Date"), "direction": "Descending"}]

        if cartesian:
            continuous = time_axis and ch.date_grain in ("day", "month", "quarter") and kind in ("line", "area", "combo")
            objects["categoryAxis"] = [{"properties": {"axisType": text("Scalar" if continuous else "Categorical")}}]
            if not series and len(measures) == 1:
                objects["legend"] = [{"properties": {"show": yes(False)}}]
            if kind in ("bar", "column") and not series and len(measures) == 1:
                objects["labels"] = [{"properties": {"show": yes(True), "color": color(self.spec.theme.text)}}]
        if kind in ("pie", "donut"):
            objects["labels"] = [{"properties": {"show": yes(True), "labelStyle": text("Percent of total")}}]

        query: dict = {"queryState": state}
        if sort:
            query["sortDefinition"] = {"sort": sort, "isDefaultSort": False}
        visual = {"visualType": vtype, "query": query}
        if objects:
            visual["objects"] = objects
        visual["visualContainerObjects"] = {"title": [{"properties": {"show": yes(True), "text": text(ch.title)}}]}
        visual["drillFilterOtherVisuals"] = True
        filters = [self.filter_container(f, ch.id) for f in ch.filters]
        if ch.top_n and ch.dimension and ch.measures and not time_axis:
            filters.append(self._top_n(ch))
        return self._container(stable_id("chart", ch.id), box, z, visual, filters)

    # ---- files ----------------------------------------------------------------------------

    def build(self) -> dict[str, dict]:
        """Return {relative path: JSON} for the Report 'definition' folder."""
        page_dir = f"pages/{self.page_id}"
        theme = theme_name(self.spec.theme)
        files: dict[str, dict] = {
            "version.json": {"$schema": VERSION_SCHEMA, "version": "2.0.0"},
            "report.json": {
                "$schema": REPORT_SCHEMA,
                "themeCollection": {
                    "baseTheme": {"name": BASE_THEME, "type": "SharedResources",
                                  "reportVersionAtImport": {"visual": "1.8.50", "report": "2.0.50", "page": "1.3.50"}},
                    "customTheme": {"name": theme + ".json", "type": "RegisteredResources",
                                    "reportVersionAtImport": {"visual": "2.4.0", "report": "3.0.0", "page": "2.0.0"}},
                },
                "resourcePackages": [
                    {"name": "SharedResources", "type": "SharedResources",
                     "items": [{"name": BASE_THEME, "path": f"BaseThemes/{BASE_THEME}.json", "type": "BaseTheme"}]},
                    {"name": "RegisteredResources", "type": "RegisteredResources",
                     "items": [{"name": theme + ".json", "path": theme + ".json", "type": "CustomTheme"}]},
                ],
                "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True,
                             "allowChangeFilterTypes": True, "useEnhancedTooltips": True,
                             "useDefaultAggregateDisplayName": True},
            },
            "pages/pages.json": {"$schema": PAGES_SCHEMA, "pageOrder": [self.page_id], "activePageName": self.page_id},
        }
        page = {"$schema": PAGE_SCHEMA, "name": self.page_id, "displayName": (self.spec.title or "Dashboard")[:50],
                "displayOption": "FitToPage" if self.layout.height <= 800 else "FitToWidth",
                "height": self.layout.height, "width": self.layout.width}
        if self.spec.filters:
            page["filterConfig"] = {"filters": [self.filter_container(f, "page") for f in self.spec.filters]}
        files[f"{page_dir}/page.json"] = page

        slicers = {s.id: s for s in self.spec.slicers}
        for z, box in enumerate(self.layout.boxes):
            if box.kind == "title":
                v = self.title_visual(box, z)
            elif box.kind == "slicer":
                v = self.slicer_visual(slicers[box.ref], box, z)
            elif box.kind == "kpi":
                v = self.kpi_visual(self.spec.measure(box.ref), box, z)
            else:
                v = self.chart_visual(self.spec.chart(box.ref), box, z)
            files[f"{page_dir}/visuals/{v['name']}/visual.json"] = v
        return files
