"""Data Profiling Agent: what is in this table?

Pure pandas, no AI. It classifies each raw column, converts the table to clean types (never
touching the original), and describes the result. Personal-looking columns are marked so
their values are never sent to the AI provider.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from dashboard.specification import DataType
from utils.value_parsing import detect_currency, missing_mask, parse_dates, parse_numbers

SEMANTIC_LABELS = {
    "revenue": "Financial metric (income)", "profit": "Financial metric (profit)",
    "cost": "Financial metric (cost)", "price": "Price per unit", "quantity": "Volume metric",
    "rate": "Rate or percentage", "salary": "Pay metric", "rating": "Score or rating", "age": "Age",
    "budget": "Target or budget", "stock": "Stock level", "metric": "Numeric metric",
    "id": "Identifier", "time": "Time dimension", "geography": "Geographic dimension",
    "product": "Product dimension", "customer": "Customer dimension", "people": "People dimension",
    "department": "Organisation dimension", "channel": "Channel dimension",
    "status": "Status dimension", "dimension": "Category dimension", "flag": "Yes / No flag",
    "text": "Free text",
}

# Order matters: the first match wins. Patterns run on the name split into lower-case words.
_SEMANTIC_RULES: list[tuple[str, str]] = [
    ("id", r"\b(id|ids|no|number|code|key|uuid|sku|ref|reference|invoice|index|serial)\b$|\b(order|invoice|transaction|ticket|employee|customer|product) (id|no|number|code)\b"),
    ("rate", r"\b(rate|ratio|percent|percentage|pct|margin|ctr|roi|discount|share)\b|%"),
    ("price", r"\bunit (cost|price)\b|\b(cost|price) per\b"),
    ("budget", r"\b(budget|target|goal|quota|forecast|plan)\b"),
    ("profit", r"\b(profit|earnings|net income|ebitda|gain)\b"),
    ("cost", r"\b(cost|costs|cogs|expense|expenses|spend|spent|expenditure|freight|shipping cost|tax)\b"),
    ("price", r"\b(price|unit price|mrp|unit cost|rate per)\b"),
    ("salary", r"\b(salary|income|wage|wages|pay|ctc|compensation|bonus)\b"),
    ("revenue", r"\b(sales|sale|revenue|turnover|amount|total|value|gmv|billing|collections?)\b"),
    ("stock", r"\b(stock|inventory|on hand|reorder|warehouse qty)\b"),
    ("quantity", r"\b(quantity|qty|units?|volume|count|orders|clicks|impressions|visits|conversions|leads|sessions|items)\b"),
    ("rating", r"\b(rating|score|satisfaction|nps|stars|grade|marks|performance)\b"),
    ("age", r"\b(age|tenure|years|experience|days|hours|duration|minutes)\b"),
]
_DIMENSION_RULES: list[tuple[str, str]] = [
    ("time", r"\b(year|month|quarter|week|day|weekday|date|period)\b"),
    ("geography", r"\b(region|country|state|city|territory|zone|location|area|branch|store|province|pincode|zip)\b"),
    ("status", r"\b(status|stage|priority|attrition|churn|result|outcome|payment)\b"),
    ("channel", r"\b(channel|source|campaign|medium|platform|segment tool|mode|ship mode)\b"),
    ("department", r"\b(department|dept|team|division|business unit|job|role|designation|position)\b"),
    ("product", r"\b(product|item|category|sub category|subcategory|brand|model|sku|type)\b"),
    ("customer", r"\b(customer|client|segment|account|company|buyer)\b"),
    ("people", r"\b(name|employee|manager|salesperson|sales person|rep|agent|owner|gender|sex)\b"),
]
_PERSONAL = re.compile(
    r"\b(email|e mail|mail|phone|mobile|contact|address|aadhaar|aadhar|pan|ssn|passport|dob|birth|"
    r"(customer|employee|client|person|full|first|last|patient|student|user|contact) ?name|^name$)\b", re.I)


class ColumnProfile(BaseModel):
    name: str
    original_name: str
    dtype: DataType
    semantic: str
    missing: int
    unique: int
    examples: list[str] = Field(default_factory=list)
    values: list[str] = Field(default_factory=list)  # every value, for small categories only
    minimum: float | None = None
    maximum: float | None = None
    mean: float | None = None
    total: float | None = None
    date_min: str | None = None
    date_max: str | None = None
    unparsed: int = 0  # values that did not fit the chosen type and became blank
    personal: bool = False
    currency: str = ""

    @property
    def is_numeric(self) -> bool:
        return self.dtype in ("integer", "decimal")

    @property
    def is_dimension(self) -> bool:
        return self.dtype in ("category", "boolean") or (self.dtype == "text" and self.semantic != "id")

    @property
    def semantic_label(self) -> str:
        return SEMANTIC_LABELS.get(self.semantic, self.semantic)


class DatasetProfile(BaseModel):
    dataset_name: str
    table_name: str
    n_rows: int
    n_cols: int
    duplicate_rows: int
    missing_cells: int
    columns: list[ColumnProfile]
    notes: list[str] = Field(default_factory=list)

    def col(self, name: str | None) -> ColumnProfile | None:
        if name is None:
            return None
        return next((c for c in self.columns if c.name.lower() == name.lower()), None)

    def by_semantic(self, *kinds: str, numeric: bool | None = None) -> list[ColumnProfile]:
        return [c for c in self.columns if c.semantic in kinds
                and (numeric is None or c.is_numeric == numeric)]

    @property
    def dates(self) -> list[ColumnProfile]:
        return [c for c in self.columns if c.dtype == "date"]

    @property
    def numerics(self) -> list[ColumnProfile]:
        return [c for c in self.columns if c.is_numeric]

    @property
    def dimensions(self) -> list[ColumnProfile]:
        """Columns that make sensible chart categories: not IDs, not almost-unique text."""
        out = [c for c in self.columns if c.dtype in ("category", "boolean") and c.unique >= 2]
        out += [c for c in self.columns if c.dtype == "text" and c.semantic not in ("id", "text")
                and 2 <= c.unique <= max(50, self.n_rows * 0.5)]
        return out


def words(name: str) -> str:
    """'OrderDate', 'order_date' and 'Order-Date' all become 'order date'."""
    name = re.sub(r"\b(YoY|MoM|YtD)\b", lambda m: m[1].lower(), str(name))
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name))
    s = re.sub(r"[_\-./()#:]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def infer_dtype(series: pd.Series, name: str) -> DataType:
    """Choose the type that at least 90% of the non-blank values support."""
    miss = missing_mask(series)
    present = series[~miss]
    if present.empty:
        return "text"
    sample = present if len(present) <= 5000 else present.sample(5000, random_state=1)
    text = sample.astype(str).str.strip().str.lower()
    if text.isin({"true", "false", "yes", "no", "y", "n"}).all() and text.nunique() <= 2:
        return "boolean" if text.isin({"true", "false"}).all() else "category"

    w = words(name)
    dates, _ = parse_dates(sample)
    looks_numeric = sample.map(lambda v: isinstance(v, (int, float, np.number)) and not isinstance(v, bool)).mean()
    if looks_numeric < 0.5 and dates.notna().mean() >= 0.9:
        return "date"
    numbers = parse_numbers(sample)
    if numbers.notna().mean() >= 0.9:
        # Leading zeros ("00123") mean a code, not a quantity.
        if text.str.fullmatch(r"0\d+").mean() > 0.1:
            return "text"
        good = numbers.dropna()
        whole = bool(np.all(np.equal(np.mod(good, 1), 0)))
        return "integer" if whole and good.abs().max() < 9e15 else "decimal"
    n_unique = text.nunique()
    if n_unique <= 50 or n_unique / len(text) <= 0.05:
        if not re.search(r"\b(id|email|phone|address|comment|notes?|description)\b", w) or n_unique <= 20:
            return "category"
    return "text"


def infer_semantic(name: str, dtype: DataType, unique: int, n_rows: int) -> str:
    w = words(name)
    if dtype == "date":
        return "time"
    if dtype in ("integer", "decimal"):
        if re.fullmatch(r"(fiscal |order |sales )?(year|month|quarter|week|day)( (no|number))?", w):
            return "time"
        for sem, pattern in _SEMANTIC_RULES:
            if re.search(pattern, w):
                if sem == "id" and dtype == "decimal":
                    continue
                return sem
        return "metric"
    if dtype == "boolean":
        return "flag"
    if re.search(_SEMANTIC_RULES[0][1], w) and unique > 20:
        return "id"
    for sem, pattern in _DIMENSION_RULES:
        if re.search(pattern, w):
            return sem
    if dtype == "category":
        return "dimension"
    return "text"


def safe_column_names(names: list[str]) -> list[str]:
    """Names Power BI accepts: no [ ], trimmed, unique without regard to case."""
    out, used = [], set()
    for i, raw in enumerate(names):
        n = str(raw).replace("[", "(").replace("]", ")")
        n = re.sub(r"[\x00-\x1f]+", " ", n)
        n = re.sub(r"\s+", " ", n).strip()
        if not n or n.lower().startswith("unnamed:"):
            n = f"Column {i + 1}"
        base, k = n[:100], 2
        n = base
        while n.lower() in used:
            n = f"{base} {k}"
            k += 1
        used.add(n.lower())
        out.append(n)
    return out


def safe_table_name(dataset_name: str) -> str:
    stem = re.sub(r"\.[A-Za-z]+$", "", dataset_name)
    stem = re.sub(r"[^\w]+", " ", stem, flags=re.UNICODE).replace("_", " ")
    stem = re.sub(r"\s+", " ", stem).strip()[:40].strip()
    if not stem or stem.lower() in {"calendar", "date", "measures", "data"}:
        stem = f"{stem} Table".strip()
    return stem


def suggest_columns(raw: pd.DataFrame) -> pd.DataFrame:
    """The editable starting point for the 'rename columns / fix types' grid."""
    names = safe_column_names(list(raw.columns))
    return pd.DataFrame({
        "original": [str(c) for c in raw.columns],
        "name": names,
        "type": [infer_dtype(raw.iloc[:, i], n) for i, n in enumerate(names)],
        "keep": [not missing_mask(raw.iloc[:, i]).all() for i in range(raw.shape[1])],
    })


def profile_table(df: pd.DataFrame, types: dict[str, DataType], dataset_name: str, table_name: str,
                  original_names: dict[str, str] | None = None, unparsed: dict[str, int] | None = None,
                  currencies: dict[str, str] | None = None, notes: list[str] | None = None) -> DatasetProfile:
    """Describe an already prepared (typed) table."""
    cols: list[ColumnProfile] = []
    for name in df.columns:
        s, dtype = df[name], types[name]
        present = s.dropna()
        unique = int(present.nunique())
        p = ColumnProfile(
            name=name, original_name=(original_names or {}).get(name, name), dtype=dtype,
            semantic=infer_semantic(name, dtype, unique, len(df)), missing=int(s.isna().sum()),
            unique=unique, unparsed=(unparsed or {}).get(name, 0),
            personal=bool(_PERSONAL.search(words(name))), currency=(currencies or {}).get(name, ""))
        if p.is_numeric and len(present):
            p.minimum, p.maximum = float(present.min()), float(present.max())
            p.mean, p.total = float(present.mean()), float(present.sum())
            p.examples = [f"{v:g}" for v in present.unique()[:3]]
        elif dtype == "date" and len(present):
            p.date_min, p.date_max = f"{present.min():%Y-%m-%d}", f"{present.max():%Y-%m-%d}"
            p.examples = [f"{v:%Y-%m-%d}" for v in present.head(3)]
        elif len(present):
            counts = present.value_counts()
            p.examples = [str(v)[:60] for v in counts.index[:5]]
            if dtype in ("category", "boolean") and unique <= 60:
                p.values = [str(v) for v in counts.index]
        cols.append(p)
    return DatasetProfile(
        dataset_name=dataset_name, table_name=table_name, n_rows=len(df), n_cols=df.shape[1],
        duplicate_rows=int(df.duplicated().sum()), missing_cells=int(df.isna().sum().sum()),
        columns=cols, notes=notes or [])


def quality_issues(profile: DatasetProfile, df: pd.DataFrame) -> list[dict]:
    """Plain-language data quality findings, each backed by a count."""
    out: list[dict] = []

    def add(sev: str, col: str, issue: str, count: int, advice: str) -> None:
        out.append({"severity": sev, "column": col, "issue": issue, "count": int(count), "advice": advice})

    if profile.duplicate_rows:
        add("medium", "(whole row)", "Exact duplicate rows", profile.duplicate_rows,
            "Turn on 'Remove exact duplicate rows' if they are not genuine repeats.")
    for c in profile.columns:
        if c.missing:
            share = c.missing / max(1, profile.n_rows)
            add("high" if share > 0.3 else "medium" if share > 0.05 else "low", c.name,
                f"Blank values ({share:.1%})", c.missing, "Blanks are kept as blank, never filled in.")
        if c.unparsed:
            add("high", c.name, f"Values that are not a valid {c.dtype}", c.unparsed,
                "They were left blank in the prepared data. Check them, or change the column type.")
        if c.unique == 1:
            add("low", c.name, "Only one distinct value", profile.n_rows, "Not useful for charts or slicers.")
        if c.is_numeric and c.semantic in ("revenue", "quantity", "price", "cost", "salary", "stock", "age"):
            neg = int((df[c.name] < 0).sum())
            if neg:
                add("medium", c.name, "Negative values", neg, "Check whether these are returns or typing errors.")
        if c.is_numeric and c.semantic not in ("id", "time"):
            s = df[c.name].dropna().astype(float)
            if len(s) >= 20:
                q1, q3 = s.quantile([0.25, 0.75])
                iqr = q3 - q1
                if iqr > 0:
                    n = int(((s < q1 - 3 * iqr) | (s > q3 + 3 * iqr)).sum())
                    if n:
                        add("low", c.name, "Unusually large or small values", n, "Check the extremes before trusting totals.")
        if c.dtype == "category":
            vals = df[c.name].dropna().astype(str)
            groups = vals.groupby(vals.str.strip().str.lower()).nunique()
            n = int((groups > 1).sum())
            if n:
                add("medium", c.name, "Same category written in different ways", n,
                    "For example 'north' and 'North' show as separate bars.")
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda d: (order[d["severity"]], -d["count"]))


__all__ = ["ColumnProfile", "DatasetProfile", "suggest_columns", "profile_table", "quality_issues",
           "words", "safe_table_name", "safe_column_names", "infer_dtype", "detect_currency"]
