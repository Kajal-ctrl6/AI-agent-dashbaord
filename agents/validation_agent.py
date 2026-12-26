"""Validation Agent: a draft (from AI, offline rules or the user) becomes a safe specification.

Everything that enters the specification goes through here. Items that do not fit the data
are left out and explained; they are never replaced by something else.
"""
from __future__ import annotations

from agents.chart_recommendation_agent import detail_columns
from agents.column_resolver import resolve, suggest
from agents.data_profiler import DatasetProfile
from agents.drafts import DashboardDraft, DraftChart, DraftFilter, DraftKpi, DraftSlicer, DraftTheme
from dashboard.specification import (THEMES, ChartSpec, DashboardSpec, FilterSpec, Issue, LayoutSpec, MeasureSpec, SlicerSpec,
                                     ThemeSpec)
from powerbi.theme_generator import custom_theme
from powerbi.validator import validate_dax, validate_measures

_NUMERIC_AGGS = {"SUM", "AVERAGE", "MEDIAN", "MIN", "MAX"}


def types_of(profile: DatasetProfile) -> dict[str, str]:
    return {c.name: c.dtype for c in profile.columns}


def build_spec(draft: DashboardDraft, profile: DatasetProfile, overrides: dict[str, str] | None = None) -> tuple[DashboardSpec, list[Issue]]:
    issues: list[Issue] = []
    dates = [c.name for c in profile.dates if c.unique]
    date = resolve(draft.date_column, profile).column if draft.date_column else None
    if date not in dates:
        date = dates[0] if dates else None
    symbols = [c.currency for c in profile.columns if c.currency]
    spec = DashboardSpec(title=draft.title.strip()[:80] or "Dashboard", subtitle=draft.subtitle.strip()[:120], domain=draft.domain[:40],
                         date_column=date, currency_symbol=symbols[0] if symbols else "", theme=make_theme(draft.theme))
    add_kpis(spec, draft.kpis, profile, issues, overrides)
    for c in draft.charts:
        if made := make_chart(c, spec, profile, issues, overrides):
            spec.charts.append(made)
    for s in draft.slicers:
        if made := make_slicer(s, spec, profile, issues, overrides):
            spec.slicers.append(made)
    for f in draft.filters:
        if made := make_filter(f, spec, profile, issues):
            spec.filters.append(made)
    cols = [m.column for c in draft.layout.detail_columns if (m := resolve(c, profile)).ok]
    spec.layout = LayoutSpec(template=draft.layout.template, slicer_position=draft.layout.slicer_position,
                             compact_kpis=draft.layout.compact_kpis, detail_table=draft.layout.detail_table,
                             detail_columns=cols or detail_columns(profile, date))
    sync_detail_table(spec, profile)
    drop_unused_helpers(spec)
    return spec, issues


def add_kpis(spec: DashboardSpec, kpis: list[DraftKpi], profile: DatasetProfile, issues: list[Issue],
             overrides: dict[str, str] | None = None) -> list[str]:
    """Add measures whose columns and building blocks exist. Returns the names that were added."""
    pending, added = list(kpis), []
    renamed: dict[str, str] = {}
    cols = {c.name.lower() for c in profile.columns}
    while pending:
        progress = False
        for k in list(pending):
            needs = [n for n in (k.measure_a, k.measure_b) if n]
            if any(spec.measure(renamed.get(n.lower(), n)) is None for n in needs):
                continue
            pending.remove(k)
            progress = True
            m, problem = _measure(k, spec, profile, renamed, overrides)
            if problem:
                issues.append(problem)
                continue
            twin = next((x for x in spec.measures if x.model_dump(exclude={"name", "explanation", "show_card", "format"})
                         == m.model_dump(exclude={"name", "explanation", "show_card", "format"})), None)
            if twin:
                twin.show_card = twin.show_card or m.show_card
                renamed[k.name.lower()] = twin.name
                added.append(twin.name)
                continue
            name, i = m.name, 2
            while spec.measure(name) or name.lower() in cols:
                name = f"Total {m.name}" if i == 2 and m.name.lower() in cols else f"{m.name} {i}"
                i += 1
            renamed[k.name.lower()] = name
            m.name = name
            spec.measures.append(m)
            added.append(name)
        if not progress:
            break
    for k in pending:
        lack = [n for n in (k.measure_a, k.measure_b) if n and spec.measure(renamed.get(n.lower(), n)) is None]
        issues.append(Issue(level="warning", message=f"KPI '{k.name}' was left out: it needs {' and '.join(lack)}, which is not available."))
    spec._renamed.update(renamed)
    return added


def _measure(k: DraftKpi, spec: DashboardSpec, profile: DatasetProfile, renamed: dict[str, str],
             overrides: dict[str, str] | None) -> tuple[MeasureSpec | None, Issue | None]:
    def out(why: str, numeric: bool | None = None) -> tuple[None, Issue]:
        opts = suggest(profile, numeric)
        return None, Issue(level="warning", message=f"KPI '{k.name}' was left out: {why}",
                           suggestion=f"Columns you could use: {', '.join(opts)}." if opts and numeric is not None else "")

    def real(n: str | None) -> str | None:
        return spec.measure(renamed.get(n.lower(), n)).name if n else None

    data = dict(name=k.name, kind=k.kind, format=k.format, explanation=k.explanation, show_card=k.show_card)
    if k.kind == "custom":
        problems = validate_dax(k.custom_dax or "", profile.table_name, types_of(profile), [m.name for m in spec.measures],
                                bool(spec.date_column), k.name)
        if problems:
            return out("its DAX did not pass the checks. " + " ".join(problems))
        return MeasureSpec(**data, custom_dax=k.custom_dax), None
    if k.kind in ("ratio", "difference"):
        if not (k.measure_a and k.measure_b):
            return out("it needs two other measures.")
        return MeasureSpec(**data, measure_a=real(k.measure_a), measure_b=real(k.measure_b)), None
    if k.kind in ("yoy_growth", "mom_growth", "ytd"):
        if not spec.date_column:
            return out("it compares periods, and the data has no date column.")
        if not k.measure_a:
            return out("it needs a base measure.")
        return MeasureSpec(**data, measure_a=real(k.measure_a)), None
    if k.kind in ("aggregate", "sum_product"):
        agg = k.aggregation or "SUM"
        need_number = k.kind == "sum_product" or agg in _NUMERIC_AGGS
        found = []
        for wanted in [k.column] + ([k.column2] if k.kind == "sum_product" else []):
            m = resolve(wanted, profile, overrides=overrides)
            if m.status == "ambiguous":
                return None, Issue(level="question", message=f"KPI '{k.name}': '{wanted}' could mean more than one column. Which one?",
                                   phrase=(wanted or "").lower(), options=m.options)
            if not m.ok:
                return out(f"the data has no column '{wanted}'.", need_number)
            if need_number and not profile.col(m.column).is_numeric:
                return out(f"{agg} needs numbers, but {m.column} is {profile.col(m.column).dtype}.", True)
            found.append(m.column)
        data |= dict(column=found[0], column2=found[1] if len(found) > 1 else None, aggregation=agg if k.kind == "aggregate" else None)
    if k.filter_column:
        m = resolve(k.filter_column, profile, overrides=overrides)
        c = profile.col(m.column)
        if not c or k.filter_value is None:
            return out(f"its filter column '{k.filter_column}' does not exist.", False)
        value = next((v for v in c.values if v.lower() == str(k.filter_value).lower()), None)
        if c.values and value is None:
            return out(f"{c.name} has no value '{k.filter_value}'. It has: {', '.join(c.values[:8])}.")
        data |= dict(filter_column=c.name, filter_value=value or str(k.filter_value))
    return MeasureSpec(**data), None


def make_chart(c: DraftChart, spec: DashboardSpec, profile: DatasetProfile, issues: list[Issue],
               overrides: dict[str, str] | None = None) -> ChartSpec | None:
    renamed = spec._renamed

    def out(why: str, numeric: bool | None = False) -> None:
        opts = suggest(profile, numeric)
        issues.append(Issue(level="warning", message=f"Chart '{c.title}' was left out: {why}",
                            suggestion=f"Columns you could use: {', '.join(opts)}." if opts else ""))

    names = []
    for n in c.measures:
        m = spec.measure(renamed.get(n.lower(), n))
        if not m:
            return out(f"the measure '{n}' is not available.", True)
        if m.name not in names:
            names.append(m.name)
    dim, series = None, None
    if c.dimension:
        m = resolve(c.dimension, profile, overrides=overrides)
        if m.status == "ambiguous":
            issues.append(Issue(level="question", message=f"Chart '{c.title}': '{c.dimension}' could mean more than one column. Which one?",
                                phrase=c.dimension.lower(), options=m.options))
            return None
        if not m.ok:
            return out(f"the data has no column '{c.dimension}'.")
        dim = m.column
    if c.series:
        m = resolve(c.series, profile, overrides=overrides)
        if not m.ok:
            return out(f"the data has no column '{c.series}'.")
        series = m.column if m.column != dim else None
    if series == spec.date_column and series:
        issues.append(Issue(level="info", message=f"Chart '{c.title}': the date cannot be the legend, so it was dropped from it."))
        series = None
    cols = [m.column for x in c.columns if (m := resolve(x, profile, overrides=overrides)).ok]
    kind = c.chart_type
    if kind == "table":
        if not cols and not names:
            cols = detail_columns(profile, spec.date_column)
    elif not names:
        return out("it has no measure to show.", True)
    elif kind != "gauge" and not dim:
        return out("it has no category to compare.")
    if kind == "scatter" and len(names) < 2:
        return out("a scatter chart needs two measures.", True)
    if kind == "combo" and len(names) < 2:
        kind = "column"
    if series and profile.col(series).unique > 12 and kind not in ("matrix", "scatter"):
        issues.append(Issue(level="info", message=f"Chart '{c.title}': {series} has {profile.col(series).unique} values, too many for a "
                                                  "legend, so the chart is not split by it."))
        series = None
    if series and len(names) > 1 and kind not in ("scatter", "matrix"):
        names = names[:1]
    is_date = dim == spec.date_column and dim is not None
    filters = [f for x in c.filters if (f := make_filter(x, spec, profile, issues))]
    return ChartSpec(title=c.title.strip()[:90] or "Chart", chart_type=kind, dimension=dim,
                     date_grain=(c.date_grain or "month") if is_date else None, measures=names, series=series,
                     columns=cols if kind == "table" else [], top_n=None if is_date else (min(max(c.top_n, 1), 100) if c.top_n else None),
                     sort="category" if is_date else c.sort, filters=filters, width="full" if kind == "table" and cols else c.width, reason=c.reason)


def make_slicer(s: DraftSlicer, spec: DashboardSpec, profile: DatasetProfile, issues: list[Issue],
                overrides: dict[str, str] | None = None) -> SlicerSpec | None:
    m = resolve(s.column, profile, overrides=overrides)
    if not m.ok:
        issues.append(Issue(level="warning", message=f"The slicer '{s.column}' was left out: no column matches it.",
                            suggestion=f"Columns you could use: {', '.join(suggest(profile, False))}."))
        return None
    c = profile.col(m.column)
    part = (s.date_part or "date") if c.name == spec.date_column else None
    mode = "range" if part == "date" else s.mode
    if mode == "range" and not (c.is_numeric or c.dtype == "date"):
        mode = "multi"
    if any(x.column == c.name and x.date_part == part for x in spec.slicers):
        return None
    values = [v for v in s.default_values if _valid_value(v, c, part)]
    return SlicerSpec(column=c.name, date_part=part, mode=mode, default_values=values)


def make_filter(f: DraftFilter, spec: DashboardSpec, profile: DatasetProfile, issues: list[Issue]) -> FilterSpec | None:
    m = resolve(f.column, profile)
    c = profile.col(m.column)
    if not c:
        issues.append(Issue(level="warning", message=f"The filter on '{f.column}' was left out: no column matches it."))
        return None
    part = (f.date_part or "date") if c.name == spec.date_column else None
    values = [v for v in f.values if _valid_value(v, c, part)]
    if f.operator in ("in", "not_in") and c.values:
        values = [next(x for x in c.values if x.lower() == v.lower()) for v in values]
    if not values or (f.operator == "between" and len(values) < 2):
        issues.append(Issue(level="warning", message=f"The filter on '{c.name}' was left out: {', '.join(f.values) or 'no value'} is not in that column.",
                            suggestion=f"Values: {', '.join(c.values[:8])}." if c.values else ""))
        return None
    if f.operator in ("gte", "lte", "between") and not (c.is_numeric or c.dtype == "date"):
        issues.append(Issue(level="warning", message=f"The filter on '{c.name}' was left out: it is not a number or date column."))
        return None
    return FilterSpec(column=c.name, date_part=part, operator=f.operator, values=values)


def _valid_value(v: str, c, part: str | None) -> bool:
    try:
        if part == "year" or c.is_numeric:
            float(v)
            return True
        if part == "date" or c.dtype == "date":
            import pandas as pd
            return not pd.isna(pd.Timestamp(v))
    except (ValueError, TypeError):
        return False
    if part == "quarter":
        return v in ("Q1", "Q2", "Q3", "Q4")
    if part == "month":
        from dashboard.measures import MONTHS
        return v in MONTHS
    return not c.values or v.lower() in {x.lower() for x in c.values}


def make_theme(t: DraftTheme) -> ThemeSpec:
    if t.preset != "Custom" and t.preset in THEMES:
        return THEMES[t.preset].model_copy(deep=True)
    try:
        return custom_theme(t.accent or "#00D995", t.background, t.mode)
    except (ValueError, IndexError):
        return ThemeSpec()


DETAIL_TITLE = "Detail Table"


def sync_detail_table(spec: DashboardSpec, profile: DatasetProfile) -> None:
    """Make the detail table chart agree with the layout switch."""
    have = [c for c in spec.charts if c.chart_type == "table" and c.columns]
    if spec.layout.detail_table and not have:
        cols = [c for c in spec.layout.detail_columns if profile.col(c)] or detail_columns(profile, spec.date_column)
        spec.charts.append(ChartSpec(title=DETAIL_TITLE, chart_type="table", columns=cols, width="full", sort="category",
                                     reason="The single records behind the totals."))
    elif not spec.layout.detail_table:
        spec.charts = [c for c in spec.charts if c not in have]


def drop_unused_helpers(spec: DashboardSpec) -> None:
    """Remove hidden measures nothing refers to."""
    while True:
        used = {n.lower() for c in spec.charts for n in c.measures}
        for m in spec.measures:
            used |= {n.lower() for n in (m.measure_a, m.measure_b) if n}
            if m.custom_dax:
                used |= {x.name.lower() for x in spec.measures if f"[{x.name.lower()}]" in m.custom_dax.lower()}
        keep = [m for m in spec.measures if m.show_card or m.name.lower() in used]
        if len(keep) == len(spec.measures):
            return
        spec.measures = keep


def spec_problems(spec: DashboardSpec, profile: DatasetProfile) -> list[str]:
    """Final gate before export: everything the specification points to must exist."""
    types, out = types_of(profile), []
    if spec.date_column and types.get(spec.date_column) != "date":
        out.append(f"The date column '{spec.date_column}' is not a date in the prepared data.")
    for n, p in validate_measures(spec, profile.table_name, types).items():
        out.append(f"KPI '{n}': {' '.join(p)}")
    for c in spec.charts:
        out += [f"Chart '{c.title}': measure '{n}' does not exist." for n in c.measures if not spec.measure(n)]
        out += [f"Chart '{c.title}': column '{x}' does not exist." for x in [c.dimension, c.series, *c.columns] if x and x not in types]
        if c.chart_type not in ("table", "gauge") and not (c.dimension and c.measures):
            out.append(f"Chart '{c.title}' needs a category and at least one measure.")
        if c.chart_type in ("scatter", "combo") and len(c.measures) < 2:
            out.append(f"Chart '{c.title}': a {c.chart_type} chart needs two measures.")
        if c.chart_type == "gauge" and not c.measures:
            out.append(f"Chart '{c.title}': a gauge needs a measure.")
        if c.chart_type == "table" and not (c.columns or c.measures):
            out.append(f"Chart '{c.title}': a table needs at least one column.")
    for s in spec.slicers:
        if s.column not in types:
            out.append(f"The slicer column '{s.column}' does not exist.")
    for f in [*spec.filters, *(f for c in spec.charts for f in c.filters)]:
        if f.column not in types:
            out.append(f"The filter column '{f.column}' does not exist.")
        elif not f.values or (f.operator == "between" and len(f.values) != 2):
            out.append(f"The filter on '{f.column}' has no value.")
    return out

