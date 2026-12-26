"""Chart Recommendation Agent: which chart suits which question, and reading chart requests."""
from __future__ import annotations

import re

from agents.column_resolver import resolve, suggest
from agents.data_profiler import ColumnProfile, DatasetProfile, words
from agents.dax_agent import KpiResult, MeasureBook, parse_kpi, title_case
from agents.drafts import DraftChart, chart

_TYPES: list[tuple[str, str]] = [
    ("stacked_bar", r"\bstacked horizontal bar( chart| graph)?s?\b|\bstacked bar( chart| graph)?s?\b"),
    ("stacked_column", r"\bstacked column( chart| graph)?s?\b|\bstacked chart\b"),
    ("combo", r"\b(combo|combination|line and column|column and line|dual axis)( chart| graph)?s?\b"),
    ("bar", r"\bhorizontal bar( chart| graph)?s?\b|\bbar( chart| graph)s?\b|\bbars?\b"),
    ("column", r"\b(vertical bar|clustered column|column)( chart| graph)s?\b|\bcolumn chart\b"),
    ("line", r"\bline( chart| graph)?s?\b"), ("area", r"\barea (chart|graph)s?\b"),
    ("donut", r"\b(donut|doughnut|ring)( chart| graph)?s?\b"), ("pie", r"\bpie( chart| graph)?s?\b"),
    ("scatter", r"\b(scatter|bubble)( plot| chart| graph)?s?\b"), ("matrix", r"\b(matrix|pivot table|cross ?tab|heat ?map)\b"),
    ("gauge", r"\b(gauge|speedometer)( chart)?s?\b"), ("table", r"\b(data |detail(ed)? |summary )?tables?\b"),
]
_UNSUPPORTED = {r"\b(tree ?map)( chart)?\b": ("Treemap", "bar"), r"\b(waterfall)( chart)?\b": ("Waterfall chart", "column"),
                r"\b(funnel)( chart)?\b": ("Funnel chart", "bar"), r"\b(filled |shape )?map( chart| visual)?\b": ("Map", "bar"),
                r"\b(histogram)\b": ("Histogram", "column"), r"\b(radar|sankey|gantt)( chart)?\b": ("This chart type", "bar")}
_GRAIN = [("month", r"\b(monthly|month wise|monthwise|by month|per month|each month|over months|month on month)\b"),
          ("quarter", r"\b(quarterly|by quarter|per quarter)\b"), ("year", r"\b(yearly|annual|annually|by year|per year|year wise)\b"),
          ("day", r"\b(daily|by day|per day|by date|weekly|by week)\b")]
_TREND = re.compile(r"\b(trends?|over time|timeline|time series|seasonality)\b")
CHART_HINT = re.compile(r"\b(chart|graph|trends?|over time|by|top \d+|bottom \d+|top (five|ten|twenty)|distribution|breakdown|split|"
                        r"donut|doughnut|pie|scatter|matrix|gauge|heat ?map|tree ?map|map|histogram|table|segmentation|"
                        r"vs|versus|wise|per month|comparison|performance)\b")
_NUM = {"three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20}


def pick_type(text: str) -> tuple[str | None, str, str]:
    """(chart type named in the text, text without it, note about unsupported types)."""
    for rx, (label, repl) in _UNSUPPORTED.items():
        if re.search(rx, text):
            return repl, re.sub(rx, " ", text), f"{label} is not supported yet, so a {repl} chart is used instead."
    for t, rx in _TYPES:
        if re.search(rx, text):
            return t, re.sub(rx, " ", text), ""
    return None, text, ""


def best_type(c: ColumnProfile | None, is_time: bool, n_measures: int, composition: bool, has_series: bool) -> str:
    if is_time:
        return "combo" if n_measures == 2 and not has_series else "line"
    if has_series:
        return "stacked_column"
    if composition and c and c.unique <= 6:
        return "donut"
    return "bar"


def default_dimension(profile: DatasetProfile) -> ColumnProfile | None:
    dims = [c for c in profile.dimensions if c.semantic not in ("time",)]
    order = {"product": 0, "geography": 1, "department": 2, "customer": 3, "channel": 4, "dimension": 5, "status": 6, "people": 7}
    small = [c for c in dims if 2 <= c.unique <= 12] or dims
    return min(small, key=lambda c: (order.get(c.semantic, 9), c.unique), default=None)


def parse_chart(phrase: str, book: MeasureBook, date_column: str | None) -> tuple[DraftChart | None, KpiResult]:
    """Understand one chart request such as 'top 10 products by revenue as a bar chart'."""
    profile = book.profile
    raw = re.sub(r"\s+", " ", phrase.strip(" .:-•*\"'")).strip()
    note = KpiResult(phrase=raw)
    p = words(raw)
    ctype, p, unsupported = pick_type(p)
    if unsupported:
        note.notes.append(unsupported)
    p = re.sub(r"\b(please|create|add|show|display|include|using|use|with|as|chart|graph|visual|a|an|the|me|only|of|our|my|for each|for)\b", " ", p)
    p = re.sub(r"\s+", " ", p).strip()

    top_n, sort = None, "value_desc"
    if t := re.search(r"\b(top|bottom|best|worst)( (\d+|three|five|ten|fifteen|twenty))?\b", p):
        if t[3] or t[1] in ("top", "bottom"):
            top_n = max(1, min(100, _NUM.get(t[3], None) or int(t[3]))) if t[3] else 10
            sort = "value_asc" if t[1] in ("bottom", "worst") else "value_desc"
            p = (p[:t.start()] + " " + p[t.end():]).strip()
            p = re.sub(r"^(selling|performing|best selling) ", "", p)

    # ---- time charts ----
    grain = next((g for g, rx in _GRAIN if re.search(rx, p)), None)
    if grain and re.search(r"\bweek", p):
        note.notes.append("Weekly charts are not supported yet, so daily points are used.")
    if grain or _TREND.search(p):
        if not date_column:
            note.problem = f"'{raw}' needs a date column, and the data has none."
            note.suggestion = "Ask for a comparison by category instead, for example 'by " + (suggest(profile, False) or ["category"])[0] + "'."
            return None, note
        rest = p
        for _, rx in _GRAIN:
            rest = re.sub(rx, " ", rest)
        rest = re.sub(r"\s+", " ", _TREND.sub(" ", rest)).strip()
        series = None
        if by := re.search(r"\bby (.+)$", rest):
            m = resolve(by[1], profile, numeric=False, overrides=book.overrides)
            if m.ok and m.column != date_column:
                series, rest = m.column, rest[:by.start()].strip()
        names, problem = _measures(rest, book)
        if problem:
            problem.notes = note.notes + problem.notes
            return None, problem
        c = chart(_title(raw, names, None, grain or "month"), ctype or best_type(None, True, len(names), False, bool(series)),
                  dimension=date_column, date_grain=grain or "month", measures=names, series=series, sort="category",
                  reason="A line shows how a value moves over time.")
        if hires := _hires_title(names[0], date_column, grain or "month"):
            c.title = hires
        if c.chart_type in ("pie", "donut"):
            note.notes.append(f"A {c.chart_type} chart hides change over time, so a line chart is used for '{raw}'.")
            c.chart_type = "line"
        return _fix_series(c), note

    # ---- detail tables ----
    if ctype == "table" and not re.search(r"\bby\b", p):
        return chart(title_case(re.sub(r"\b(at|in) .*$", "", raw)) if len(raw) < 45 else "Details", "table",
                     columns=detail_columns(profile, date_column), width="full", sort="category",
                     reason="A table shows the single records behind the totals."), note

    # ---- "Y by X (and Z)", "X performance", "distribution of X", "X vs Y" ----
    dims: list[str] = []
    composition = bool(re.search(r"\b(distribution|breakdown|split|segmentation|share|composition|mix)\b", p))
    p = re.sub(r"\b(performance|comparison|analysis|distribution|breakdown|split|wise|composition|mix)\b", " ", p)
    p = re.sub(r"\s+", " ", p).strip()
    left, right = (p.split(" by ", 1) + [""])[:2] if " by " in f" {p}" and not p.startswith("by ") else (("", p[3:]) if p.startswith("by ") else (p, ""))
    if top_n and right:  # "top 10 products by revenue": the dimension comes first
        left, right = right, left
    if composition and not right and (n := profile.col(resolve(left, profile, numeric=True).column)) and n.unique > 30:
        cat = default_dimension(profile)
        note.problem = f"'{raw}' needs {n.name} in number ranges, which the app does not make yet."
        note.suggestion = f"Try 'average {words(n.name)} by {words(cat.name)}' instead." if cat else ""
        return None, note
    if right:
        for part in re.split(r"\band\b|,|\bby\b", right):
            if part.strip():
                m = resolve(part.strip(), profile, numeric=False, overrides=book.overrides)
                if not m.ok and (alt := resolve(part.strip(), profile, overrides=book.overrides)).ok:
                    m = alt
                if m.status == "ambiguous":
                    note.question, note.phrase = m, part.strip()
                    return None, note
                if not m.ok:
                    note.problem = f"'{raw}': no column matches '{part.strip()}'."
                    note.suggestion = f"Columns you could use instead: {', '.join(suggest(profile, False))}."
                    return None, note
                if m.status == "synonym":
                    note.notes.append(f"'{part.strip()}' was read as the column {m.column}.")
                dims.append(m.column)
        names, problem = _measures(left, book)
        if problem:
            problem.notes = note.notes + problem.notes
            return None, problem
    elif re.search(r"\b(vs|versus|against|relationship|correlation|between)\b", left):
        parts = [x.strip() for x in re.split(r"\bvs\b|\bversus\b|\bagainst\b|\band\b",
                                             re.sub(r"\b(relationship|correlation|between)\b", " ", left)) if x.strip()]
        names = []
        for part in parts[:2]:
            r = parse_kpi(part, book, show=False)
            if not r.name:
                return None, r
            names.append(r.name)
        d = default_scatter_dimension(profile)
        if len(names) < 2 or not d:
            note.problem = f"'{raw}' needs two number columns and one category column."
            return None, note
        return chart(" vs ".join(re.sub(r"^Total ", "", n) for n in names[:2]), ctype or "scatter", dimension=d, measures=names, sort="category",
                     reason=f"Each point is one {d}, so the relationship between the two values is visible."), note
    else:
        # A dimension alone ("regional performance", "customer segmentation"), or a metric with a dimension.
        m = resolve(left, profile, numeric=False, overrides=book.overrides)
        if m.ok:
            dims, names = [m.column], [book.main_metric()]
            if m.status == "synonym":
                note.notes.append(f"'{left}' was read as the column {m.column}.")
        elif m.status == "ambiguous":
            note.question, note.phrase = m, left
            return None, note
        else:
            r = parse_kpi(left, book, show=False)
            if not r.name:
                return None, r
            names = [r.name]
            if ctype == "gauge":
                return chart(title_case(raw), "gauge", measures=names, reason="A gauge shows one value on a scale."), note
            d = default_dimension(profile)
            if not d:
                note.problem = f"'{raw}' needs a category to compare."
                return None, note
            dims = [d.name]
            note.notes.append(f"'{raw}' names no category, so {d.name} is used.")
    if ctype == "gauge":
        return chart(title_case(raw), "gauge", measures=names[:2], reason="A gauge shows one value on a scale."), note

    if len(dims) > 1 and date_column in dims:  # "by region and month" is a trend split by region
        dims = [date_column] + [d for d in dims if d != date_column]
    dim = profile.col(dims[0])
    series = dims[1] if len(dims) > 1 else None
    is_time = dim.name == date_column
    c = chart("", ctype or best_type(dim, is_time, len(names), composition, bool(series)), dimension=dim.name,
              date_grain="month" if is_time else None, measures=names, series=series, top_n=top_n,
              sort="category" if is_time else sort, reason=_reason(dim, composition or ctype in ("pie", "donut"), top_n))
    if not is_time and not top_n and dim.unique > 15 and c.chart_type not in ("table", "matrix", "scatter"):
        c.top_n = 10
        note.notes.append(f"{dim.name} has {dim.unique} values, so only the top 10 are shown. You can change the number.")
    c.title = _title(raw, names, dim, None, series, c.top_n, sort)
    if is_time:
        c.title = _title(raw, names, None, "month") + (f" by {title_case(words(series))}" if series else "")
    return _fix_series(c), note


def _fix_series(c: DraftChart) -> DraftChart:
    if c.series:
        c.chart_type = {"bar": "stacked_bar", "column": "stacked_column", "pie": "stacked_bar", "donut": "stacked_bar",
                        "combo": "line"}.get(c.chart_type, c.chart_type)
        c.measures = c.measures[:1]
    return c


def _reason(dim: ColumnProfile, composition: bool, top_n: int | None) -> str:
    if top_n:
        return f"A sorted bar chart ranks the {dim.name} values, and the limit keeps it readable."
    if composition and dim.unique <= 6:
        return f"{dim.name} has only {dim.unique} values, so shares of a whole are easy to read."
    return f"Bars compare the {dim.unique} {dim.name} values side by side."


def _measures(text: str, book: MeasureBook) -> tuple[list[str], KpiResult | None]:
    text = text.strip()
    if not text or text in ("performance", "values", "data"):
        return [book.main_metric()], None
    whole = parse_kpi(text, book, show=False)
    if whole.name:
        return [whole.name], None
    parts = [x.strip() for x in re.split(r"\band\b|,|\bvs\b|\bversus\b", text) if x.strip()]
    if len(parts) > 1:
        names = []
        for part in parts[:3]:
            r = parse_kpi(part, book, show=False)
            if not r.name:
                return [], r
            names.append(r.name)
        return names, None
    return [], whole


def _title(raw: str, names: list[str], dim: ColumnProfile | None, grain: str | None, series: str | None = None,
           top_n: int | None = None, sort: str = "value_desc") -> str:
    m = " and ".join(re.sub(r"^Total ", "", n) for n in names[:2])
    if grain:
        return f"{ {'month': 'Monthly', 'quarter': 'Quarterly', 'year': 'Yearly', 'day': 'Daily'}[grain]} {m} Trend"
    d = title_case(words(dim.name))
    if top_n:
        d = re.sub(r" Name$", "", d)
        return f"{'Bottom' if sort == 'value_asc' else 'Top'} {top_n} {d if d.endswith('s') else d[:-1] + 'ies' if d.endswith('y') else d + 's'} by {m}"
    return f"{m} by {d}" + (f" and {title_case(words(series))}" if series else "")


def _hires_title(measure: str, date_column: str, grain: str) -> str:
    """Counting employees by their hire date shows new hires, not headcount over time."""
    if re.search(r"\b(hire|hired|join|joined|joining)\b", words(date_column)) and re.search(r"headcount|employees|hires|records", measure, re.I):
        return f"New Hires by {grain.capitalize()}"
    return ""


def default_scatter_dimension(profile: DatasetProfile) -> str | None:
    dims = sorted((c for c in profile.dimensions if 5 <= c.unique <= 500), key=lambda c: (c.semantic != "product", c.unique))
    return dims[0].name if dims else (default_dimension(profile).name if default_dimension(profile) else None)


def detail_columns(profile: DatasetProfile, date_column: str | None, limit: int = 8) -> list[str]:
    cols = [date_column] if date_column else []
    cols += [c.name for c in profile.by_semantic("id") if not c.personal][:1]
    cols += [c.name for c in profile.dimensions if c.name not in cols and not c.personal][:3]
    order = ["revenue", "profit", "quantity", "stock", "salary", "cost", "budget", "price"]
    nums = [c for c in profile.numerics if c.semantic not in ("id", "time") and c.name not in cols]
    cols += [c.name for c in sorted(nums, key=lambda c: order.index(c.semantic) if c.semantic in order else 9)]
    return cols[:limit]


def suitable_types(dimension: str | None, profile: DatasetProfile, date_column: str | None) -> list[str]:
    """Chart types that make sense for a dimension, best first. Used by the chart editor."""
    if not dimension:
        return ["gauge", "table"]
    if dimension == date_column:
        return ["line", "area", "column", "stacked_column", "combo", "bar", "matrix", "table"]
    c = profile.col(dimension)
    out = ["bar", "column", "stacked_bar", "stacked_column", "combo", "scatter", "matrix", "table"]
    return (["donut", "pie"] if c and c.unique <= 8 else []) + out if c and c.unique <= 8 else out


def recommend_charts(book: MeasureBook, date_column: str | None) -> list[DraftChart]:
    """Four or five charts for automatic mode, each tied to a real column."""
    profile, out = book.profile, []
    main = book.main_metric()
    counted = {m.filter_column for m in book.items}  # "Attrition Rate by Attrition" says nothing
    dims = [c for c in profile.dimensions if c.semantic != "time" and not c.personal and c.name not in counted]
    if date_column:
        span = profile.col(date_column)
        months = _months(span.date_min, span.date_max)
        g = "year" if months > 96 else "month" if months >= 3 else "day"
        out.append(chart(_title("", [main], None, g), "line", dimension=date_column, date_grain=g, measures=[main],
                         sort="category", reason=f"{date_column} covers {span.date_min} to {span.date_max}, so a line shows the trend."))
        out[0].title = _hires_title(main, date_column, g) or out[0].title
    small = [c for c in dims if 2 <= c.unique <= 12]
    order = ["product", "department", "geography", "customer", "channel", "dimension", "status", "people"]
    small.sort(key=lambda c: (order.index(c.semantic) if c.semantic in order else 9, c.unique))
    used: set[str] = set()
    second = next((m.name for m in book.items if m.show_card and m.kind == "aggregate" and m.aggregation == "SUM"
                   and m.name != main and m.format == "currency"), main)

    def add(c: ColumnProfile, metric: str, kind: str, top: int | None = None) -> None:
        used.add(c.name)
        out.append(chart(_title("", [metric], c, None, None, top), kind, dimension=c.name, measures=[metric], top_n=top,
                         reason=_reason(c, kind == "donut", top)))

    if small:
        add(small[0], main, "bar")
    rest = [c for c in small if c.name not in used]
    round_one = next((c for c in rest if c.unique <= 6 and c.semantic != small[0].semantic), rest[0] if rest else None)
    metric2 = book.profile.col(next((m.column for m in book.items if m.name == second), None))
    if round_one:
        ok_share = metric2 is None or metric2.minimum is None or metric2.minimum >= 0
        add(round_one, second if not ok_share or round_one.unique > 6 else main if second == main else second,
            "donut" if ok_share and round_one.unique <= 6 else "bar")
    big = sorted((c for c in dims if c.unique > 12 and c.semantic in ("product", "customer", "geography", "people", "dimension")),
                 key=lambda c: (c.semantic != "product", c.unique))
    if big:
        add(big[0], main, "bar", 10)
    left = [c for c in small if c.name not in used]
    ratio = next((m.name for m in book.items if m.show_card and (m.kind == "ratio" or m.aggregation == "AVERAGE")), None)
    if left and len(out) < 5:
        metric = ratio or main
        add(left[0], metric, "column")
    return out


def _months(a: str, b: str) -> int:
    y1, m1, y2, m2 = int(a[:4]), int(a[5:7]), int(b[:4]), int(b[5:7])
    return (y2 - y1) * 12 + m2 - m1 + 1
