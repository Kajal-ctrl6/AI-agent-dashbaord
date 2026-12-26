"""Calculate measures in pandas for the preview, following the same rules as the DAX.

Two tables are passed around: `df` has every filter applied, `base` has all filters except
those on dates. Growth measures need `base`, because they look at an earlier period, just as
their DAX removes the filter on the Calendar table.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from dashboard.specification import ChartSpec, DashboardSpec, FilterSpec, MeasureSpec

_AGGS = {"SUM": "sum", "AVERAGE": "mean", "MIN": "min", "MAX": "max", "MEDIAN": "median",
         "COUNT": "count", "DISTINCTCOUNT": "nunique"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _filtered(m: MeasureSpec, df: pd.DataFrame) -> pd.DataFrame:
    if not m.filter_column:
        return df
    return df[_equals(df[m.filter_column], [m.filter_value])]


def _equals(s: pd.Series, values: list) -> pd.Series:
    if pd.api.types.is_bool_dtype(s):
        want = {str(v).strip().lower() in ("true", "1", "yes") for v in values}
        return s.isin(want).fillna(False).astype(bool)
    if pd.api.types.is_numeric_dtype(s):
        return s.astype(float).isin([float(v) for v in values])
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.isin(pd.to_datetime(list(values)))
    # Power BI compares text without regard to case.
    return s.astype(str).str.lower().isin([str(v).lower() for v in values]) & s.notna()


def _num(v: object) -> float:
    return np.nan if v is None or pd.isna(v) else float(v)


def evaluate(m: MeasureSpec, spec: DashboardSpec, df: pd.DataFrame, base: pd.DataFrame | None = None) -> float:
    """The value of one measure. NaN means blank, or a hand-written DAX only Power BI can run."""
    base = df if base is None else base
    if m.custom_dax or m.kind == "custom":
        return np.nan
    if m.kind == "ratio":
        a, b = _child(m.measure_a, spec, df, base), _child(m.measure_b, spec, df, base)
        return np.nan if np.isnan(b) and np.isnan(a) else 0.0 if not b or np.isnan(b) else (0 if np.isnan(a) else a) / b
    if m.kind == "difference":
        a, b = _child(m.measure_a, spec, df, base), _child(m.measure_b, spec, df, base)
        return np.nan if np.isnan(a) and np.isnan(b) else np.nan_to_num(a) - np.nan_to_num(b)
    if m.kind in ("yoy_growth", "mom_growth", "ytd"):
        return _time_measure(m, spec, df, base)
    d = _filtered(m, df)
    if d.empty:
        return np.nan
    if m.kind == "row_count":
        return float(len(d))
    if m.kind == "sum_product":
        return _num((d[m.column].astype(float) * d[m.column2].astype(float)).sum(min_count=1))
    s = d[m.column]
    if m.aggregation == "DISTINCTCOUNT":  # DAX counts blank as a value; the DAX and this agree
        return float(s.nunique(dropna=False))
    if m.aggregation == "COUNT":
        return float(s.count()) if s.count() else np.nan
    s = s.astype(float)
    return _num(s.sum(min_count=1) if m.aggregation == "SUM" else getattr(s, _AGGS[m.aggregation])())


def _child(name: str | None, spec: DashboardSpec, df: pd.DataFrame, base: pd.DataFrame) -> float:
    m = spec.measure(name)
    return evaluate(m, spec, df, base) if m else np.nan


def _time_measure(m: MeasureSpec, spec: DashboardSpec, df: pd.DataFrame, base: pd.DataFrame) -> float:
    date, child = spec.date_column, spec.measure(m.measure_a)
    last = df[date].max() if len(df) else pd.NaT
    if child is None or pd.isna(last):
        return np.nan

    def total(start: pd.Timestamp, end: pd.Timestamp) -> float:
        part = base[(base[date] >= start) & (base[date] <= end)]
        return evaluate(child, spec, part, part)

    year_start = last.replace(month=1, day=1)
    if m.kind == "ytd":
        return total(year_start, last)
    if m.kind == "yoy_growth":
        start, back = year_start, pd.DateOffset(months=12)
        prev_end = last - back
    else:
        start, back = last.replace(day=1), pd.DateOffset(months=1)
        prev_end = start - pd.Timedelta(days=1) if last.is_month_end else last - back
    now, before = total(start, last), total(start - back, prev_end)
    return np.nan if np.isnan(before) or before == 0 else (np.nan_to_num(now) - before) / before


def date_parts(s: pd.Series, grain: str) -> pd.Series:
    if grain in ("day", "date"):
        return s
    if grain == "month":
        return s.dt.to_period("M").dt.to_timestamp()
    if grain == "quarter":
        return s.dt.to_period("Q").dt.to_timestamp()
    if grain == "year":
        return s.dt.year.astype("Int64")
    return s.dt.month.map(lambda i: MONTHS[int(i) - 1], na_action="ignore")


def slicer_values(s: pd.Series, part: str | None) -> pd.Series:
    """The values a date part has in the Calendar table ('month' and 'quarter' are names)."""
    if part == "year":
        return s.dt.year.astype("Int64")
    if part == "quarter":
        return s.dt.quarter.map(lambda q: f"Q{int(q)}", na_action="ignore")
    if part == "month":
        return date_parts(s, "month_name")
    return s


def filter_mask(f: FilterSpec, df: pd.DataFrame) -> pd.Series:
    s = slicer_values(df[f.column], f.date_part) if f.date_part else df[f.column]
    if f.operator in ("in", "not_in"):
        hit = _equals(s, f.values)
        return hit if f.operator == "in" else ~hit
    conv = pd.Timestamp if pd.api.types.is_datetime64_any_dtype(s) else float
    s = s if conv is pd.Timestamp else s.astype(float)
    if f.operator == "gte":
        return (s >= conv(f.values[0])).fillna(False)
    if f.operator == "lte":
        return (s <= conv(f.values[0])).fillna(False)
    return ((s >= conv(f.values[0])) & (s <= conv(f.values[1]))).fillna(False)


def apply_filters(df: pd.DataFrame, filters: list[FilterSpec], date_column: str | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(all filters applied, everything except date filters applied)."""
    every, no_date = pd.Series(True, index=df.index), pd.Series(True, index=df.index)
    for f in filters:
        mask = filter_mask(f, df)
        every &= mask
        if f.column != date_column:
            no_date &= mask
    return df[every], df[no_date]


def chart_data(ch: ChartSpec, spec: DashboardSpec, df: pd.DataFrame, base: pd.DataFrame) -> pd.DataFrame:
    """The grouped table behind a chart: dimension, optional series, one column per measure."""
    if ch.filters:
        date_filters = [f for f in ch.filters if f.column == spec.date_column]
        other = [f for f in ch.filters if f.column != spec.date_column]
        df = apply_filters(df, date_filters + other, spec.date_column)[0]
        base = apply_filters(base, other, spec.date_column)[0]
    ms = [m for m in (spec.measure(n) for n in ch.measures) if m]
    if ch.columns and ch.chart_type == "table":
        return df[[c for c in ch.columns if c in df.columns]]
    if not ch.dimension:
        return pd.DataFrame([{m.name: evaluate(m, spec, df, base) for m in ms}])

    is_time = ch.dimension == spec.date_column
    dim = "__dim"
    keys = date_parts(df[ch.dimension], ch.date_grain or "month") if is_time else df[ch.dimension]
    work, base_w = df.assign(**{dim: keys}), base
    if not is_time:
        base_w = base.assign(**{dim: base[ch.dimension]})
        blank = "(Blank)"
        if not (pd.api.types.is_numeric_dtype(work[dim]) or pd.api.types.is_datetime64_any_dtype(work[dim])):
            work[dim], base_w[dim] = work[dim].astype(object).fillna(blank), base_w[dim].astype(object).fillna(blank)

    if ch.top_n and not is_time and ms:
        totals = _group(ms[:1], spec, work, base_w, [dim], is_time)
        asc = ch.sort == "value_asc"
        keep = totals.sort_values(ms[0].name, ascending=asc, na_position="last")[dim].head(ch.top_n)
        work, base_w = work[work[dim].isin(keep)], base_w[base_w[dim].isin(keep)]

    by = [dim]
    if ch.series:
        work, base_w = work.assign(__series=work[ch.series].astype(object).fillna("(Blank)")), \
            base_w.assign(__series=base_w[ch.series].astype(object).fillna("(Blank)"))
        by.append("__series")
    out = _group(ms, spec, work, base_w, by, is_time)
    if is_time or ch.sort == "category" or not ms:
        if ch.date_grain == "month_name" and is_time:
            out = out.assign(__o=out[dim].map({n: i for i, n in enumerate(MONTHS)})).sort_values("__o").drop(columns="__o")
        else:
            out = out.sort_values(by)
    else:
        order = out.groupby(dim)[ms[0].name].sum().sort_values(ascending=ch.sort == "value_asc")
        out = out.assign(__o=out[dim].map({k: i for i, k in enumerate(order.index)})).sort_values("__o").drop(columns="__o")
    names = {dim: ch.dimension}
    if ch.series:
        names["__series"] = ch.series
    return out.rename(columns=names).reset_index(drop=True)


def _group(ms: list[MeasureSpec], spec: DashboardSpec, work: pd.DataFrame, base: pd.DataFrame, by: list[str],
           is_time: bool) -> pd.DataFrame:
    rows = []
    split = [b for b in by if not (is_time and b == "__dim")]  # base has no date groups
    base_groups = dict(iter(base.groupby(split, dropna=False))) if split else {}
    needs_base = any(_uses_time(m, spec) for m in ms)
    for key, part in work.groupby(by, dropna=True, observed=True):
        key = key if isinstance(key, tuple) else (key,)
        bpart = part
        if needs_base:
            k = tuple(v for v, b in zip(key, by) if b in split)
            bpart = base_groups.get(k, part) if split else base
        rows.append({**dict(zip(by, key)), **{m.name: evaluate(m, spec, part, bpart) for m in ms}})
    return pd.DataFrame(rows, columns=by + [m.name for m in ms])


def _uses_time(m: MeasureSpec, spec: DashboardSpec, depth: int = 0) -> bool:
    if m.kind in ("yoy_growth", "mom_growth", "ytd"):
        return True
    return depth < 5 and any(c and _uses_time(c, spec, depth + 1) for c in (spec.measure(m.measure_a), spec.measure(m.measure_b)))


def format_value(v: float, m: MeasureSpec, symbol: str = "", short: bool = True) -> str:
    if v is None or np.isnan(v):
        return "–"
    if m.format == "percent":
        return f"{v:.1%}"
    s = symbol if m.format == "currency" else ""
    sign, a = ("-" if v < 0 else ""), abs(v)
    if short:
        for size, unit in ((1e9, "bn"), (1e6, "M"), (1e4, "K")):
            if a >= size:
                a = a / (1e3 if unit == "K" else size)
                return f"{sign}{s}{a:,.2f}{unit}" if unit != "K" else f"{sign}{s}{a:,.1f}K"
    return f"{sign}{s}{a:,.0f}" if m.format == "integer" or a >= 1000 or float(a).is_integer() else f"{sign}{s}{a:,.2f}"
