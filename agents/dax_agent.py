"""DAX Agent: turn a KPI described in words into a structured, checked measure.

The normal route never lets an AI write DAX. Words become a definition ("sum of Sales",
"Total Profit divided by Total Sales") and powerbi.dax_generator writes the DAX from it.
Hand-written or AI-written DAX is accepted only after powerbi.validator passes it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from agents.column_resolver import VOCABULARY, Match, resolve, suggest
from agents.data_profiler import ColumnProfile, DatasetProfile, words
from agents.drafts import DraftKpi, kpi

_AVERAGE_BY_DEFAULT = {"price", "rate", "rating", "age", "salary"}
_AGG_WORDS = [("AVERAGE", r"\b(average|avg|mean)\b"), ("MEDIAN", r"\bmedian\b"),
              ("MAX", r"\b(maximum|max|highest|largest|biggest)\b"), ("MIN", r"\b(minimum|min|lowest|smallest)\b"),
              ("SUM", r"\b(total|sum of|sum|overall)\b")]
_FILLER = re.compile(r"\b(please|calculate|show|display|add|create|include|give me|i want|the|a|an|kpi|kpis|card|cards|"
                     r"metric|measure|value of|figure|percentage|percent|pct|for me|our|my|of)\b|%")
_COUNT = re.compile(r"\b(number of|count of|no of|no\.? of|how many|distinct|unique|count)\b")
# Words that ask for a rule the data does not state ("low stock": how low?).
_MODIFIERS = {"low", "high", "late", "lost", "new", "repeat", "returning", "active", "inactive", "missing", "open", "closed", "cancelled",
              "returned", "target", "forecast", "expected", "planned", "overdue", "delayed", "damaged", "out"}
_LABEL_WORDS = {"total", "sum", "of", "average", "avg", "mean", "median", "max", "maximum", "min", "minimum", "highest", "lowest", "number",
                "count", "unique", "distinct", "overall", "all", "net", "gross", "unit", "units", "per"}
_YES = ("yes", "true", "y", "1", "left", "churned", "returned", "cancelled", "resigned", "terminated")


@dataclass
class KpiResult:
    name: str | None = None  # the measure that answers the request
    problem: str = ""
    suggestion: str = ""
    question: Match | None = None
    phrase: str = ""
    notes: list[str] = field(default_factory=list)


def title_case(s: str) -> str:
    keep = {"yoy": "YoY", "mom": "MoM", "ytd": "YTD", "aov": "AOV", "hr": "HR", "id": "ID", "roi": "ROI", "ctr": "CTR"}
    small = {"by", "of", "per", "and", "vs", "in", "to", "the", "over"}
    ws = re.sub(r"[_\s]+", " ", s).strip().split(" ")
    return " ".join(keep.get(w.lower(), w.lower() if i and w.lower() in small else w[:1].upper() + w[1:]) for i, w in enumerate(ws))


def number_format(c: ColumnProfile, agg: str | None) -> str:
    if agg in ("COUNT", "DISTINCTCOUNT"):
        return "integer"
    if c.semantic in ("revenue", "profit", "cost", "price", "salary", "budget"):
        return "currency"
    if c.semantic == "rate" and c.maximum is not None and c.maximum <= 1:
        return "percent"
    return "integer" if c.dtype == "integer" and agg in ("SUM", "MIN", "MAX") else "number"


class MeasureBook:
    """Collects measures, reuses equal ones and keeps names unique."""

    def __init__(self, profile: DatasetProfile, overrides: dict[str, str] | None = None,
                 existing: list[DraftKpi] | None = None):
        self.profile, self.overrides = profile, overrides or {}
        self.items: list[DraftKpi] = list(existing or [])
        self._now: dict[str, str] = {}  # old name -> new name

    def add(self, draft: DraftKpi) -> str:
        skip = {"name", "explanation", "show_card", "format"}
        for m in self.items:
            if m.model_dump(exclude=skip) == draft.model_dump(exclude=skip):
                if draft.show_card and not m.show_card:
                    m.show_card, m.name = True, self._free_name(draft.name, m)
                return m.name
        draft.name = self._free_name(draft.name)
        self.items.append(draft)
        return draft.name

    def current(self, name: str) -> str:
        """The present name of a measure that may have been renamed since."""
        while name in self._now and self._now[name] != name:
            name = self._now[name]
        return name

    def default_name(self, m: DraftKpi) -> str:
        base = re.sub(r"^Total ", "", title_case(words(m.column)))
        return self._free_name(f"Total {base}", m)

    def _free_name(self, name: str, own: DraftKpi | None = None) -> str:
        if own and own.name == name:
            return name
        used = {m.name.lower() for m in self.items if m is not own} | {c.name.lower() for c in self.profile.columns}
        out, i = name, 2
        while out.lower() in used:
            out, i = (f"Total {name}" if i == 2 and not name.lower().startswith("total") else f"{name} {i}"), i + 1
        if own:
            self._now[own.name] = out
            self._now.pop(out, None)
            # keep other measures pointing at the renamed one
            for m in self.items:
                m.measure_a = out if m.measure_a == own.name else m.measure_a
                m.measure_b = out if m.measure_b == own.name else m.measure_b
        return out

    # ---- common building blocks -----------------------------------------------------------

    def aggregate(self, column: str, agg: str, name: str | None = None, show: bool = False) -> str:
        c = self.profile.col(column)
        label = {"SUM": "Total", "AVERAGE": "Average", "MIN": "Lowest", "MAX": "Highest", "MEDIAN": "Median",
                 "COUNT": "Count of", "DISTINCTCOUNT": "Total"}[agg]
        base = title_case(words(column))
        if agg == "DISTINCTCOUNT":
            base = _plural(re.sub(r"\b(Id|ID|No|Number|Code|Name)$", "", base).strip() or base)
        base = re.sub(r"^Total ", "", base) if label == "Total" else base
        return self.add(kpi(name or f"{label} {base}", aggregation=agg, column=c.name,
                            format=number_format(c, agg), show_card=show))

    def revenue(self, name: str | None = None, show: bool = False) -> str | None:
        """Total revenue from its column, or quantity x price when there is no such column."""
        m = resolve("revenue", self.profile, numeric=True, overrides=self.overrides)
        if m.ok:
            return self.aggregate(m.column, "SUM", name, show)
        if m.status == "ambiguous":
            return None
        q, p = self.profile.by_semantic("quantity", numeric=True), self.profile.by_semantic("price", numeric=True)
        if len(q) == 1 and len(p) == 1:
            return self.add(kpi(name or "Total Revenue", "sum_product", column=q[0].name, column2=p[0].name,
                                format="currency", show_card=show))
        return None

    def profit(self, name: str | None = None, show: bool = False) -> str | None:
        cols = self.profile.by_semantic("profit", numeric=True)
        if len(cols) == 1:
            return self.aggregate(cols[0].name, "SUM", name, show)
        costs = [c for c in self.profile.by_semantic("cost", numeric=True)]
        rev = self.revenue() if not cols and len(costs) == 1 else None
        if rev:
            cost = self.aggregate(costs[0].name, "SUM")
            return self.add(kpi(name or "Gross Profit", "difference", measure_a=rev, measure_b=cost, format="currency", show_card=show))
        return None

    def orders(self, name: str | None = None, show: bool = False) -> str | None:
        ids = [c for c in self.profile.by_semantic("id") if re.search(r"\b(order|invoice|transaction|bill|receipt)\b", words(c.name))]
        return self.aggregate(ids[0].name, "DISTINCTCOUNT", name or "Total Orders", show) if len(ids) == 1 else None

    def rows(self, name: str = "Total Records", show: bool = False) -> str:
        return self.add(kpi(name, "row_count", format="integer", show_card=show))

    def main_metric(self) -> str:
        """What charts show when the request names no metric."""
        shown = [m for m in self.items if m.show_card and m.kind in ("aggregate", "sum_product") and m.format == "currency"
                 and m.aggregation in (None, "SUM")]
        if shown:
            return shown[0].name
        if self.profile.by_semantic("salary") and not self.profile.by_semantic("revenue", numeric=True):
            return self._headcount()
        if r := self.revenue():
            return r
        for sem in ("stock", "quantity", "cost", "metric", "budget"):
            if cols := self.profile.by_semantic(sem, numeric=True):
                return self.aggregate(cols[0].name, "SUM")
        return self.rows()

    def _headcount(self) -> str:
        ids = [c for c in self.profile.by_semantic("id") if re.search(r"\b(employee|emp|staff)\b", words(c.name))]
        return self.aggregate(ids[0].name, "DISTINCTCOUNT", "Total Employees") if ids else self.rows()


def _plural(s: str) -> str:
    if s.lower().endswith(("s", "x", "ch")):
        return s
    return s[:-1] + "ies" if s.lower().endswith("y") and s[-2:-1].lower() not in "aeiou" else s + "s"


def _marketing(p: str, book: MeasureBook, name: str | None, show: bool) -> str | None:
    """Conversion rate, click rate, return on investment and return on ad spend, when their columns exist."""
    def total(rx: str) -> str | None:
        hits = [c for c in book.profile.numerics if re.search(rx, words(c.name)) and c.semantic != "rate" and "rate" not in words(c.name)]
        return book.aggregate(hits[0].name, "SUM") if len(hits) == 1 else None

    def ratio(a: str | None, b: str | None, label: str, fmt: str) -> str | None:
        return book.add(kpi(name or label, "ratio", measure_a=a, measure_b=b, format=fmt, show_card=show)) if a and b else None

    if any(words(c.name) == p for c in book.profile.columns):
        return None
    if re.search(r"\bconversion rate\b", p):
        return ratio(total(r"\bconversions?\b"), total(r"\bclicks?\b") or total(r"\b(visits?|sessions?|leads?)\b"), "Conversion Rate", "percent")
    if re.search(r"\b(ctr|click through rate|click rate)\b", p):
        return ratio(total(r"\bclicks?\b"), total(r"\bimpressions?\b"), "Click-Through Rate", "percent")
    if re.search(r"\b(roi|return on investment|roas|return on ad spend)\b", p):
        revenue, spend = book.revenue(), total(r"\b(spend|cost|investment)\b")
        if not revenue or not spend:
            return None
        if re.search(r"\b(roas|ad spend)\b", p):
            return ratio(revenue, spend, "Return on Ad Spend", "number")
        gain = book.add(kpi("Return minus Spend", "difference", measure_a=revenue, measure_b=spend, format="currency", show_card=False))
        return ratio(gain, spend, "ROI", "percent")
    return None


def parse_kpi(phrase: str, book: MeasureBook, show: bool = True) -> KpiResult:
    """Understand one KPI request and add what it needs to the book."""
    profile = book.profile
    raw = re.sub(r"\s+", " ", phrase.strip(" .:-•*\"'")).strip()
    named = re.match(r"^(?P<name>[\w %&/-]{3,60})\s*(?:=|:)\s*(?P<body>.+)$", raw)
    custom_name = title_case(named["name"]) if named else None
    p = words(named["body"] if named else raw)
    label = custom_name or title_case(re.sub(r"^(please |calculate |show |display |add |create |include |the |a |an )+", "",
                                             raw, flags=re.I).strip())
    result = KpiResult(phrase=raw)

    def missing(what: str, numeric: bool | None = True) -> KpiResult:
        result.problem = f"'{raw}' cannot be calculated: {what}"
        opts = suggest(profile, numeric)
        result.suggestion = f"Columns you could use instead: {', '.join(opts)}." if opts else ""
        return result

    def done(name: str | None) -> KpiResult:
        result.name = name
        return result

    def column(text: str, numeric: bool | None = True) -> str | None:
        clean = re.sub(r"\s+", " ", _FILLER.sub(" ", text)).strip()
        m = resolve(clean, profile, numeric=numeric, overrides=book.overrides)
        if m.status == "synonym":
            result.notes.append(f"'{clean}' was read as the column {m.column}.")
        if m.status == "ambiguous":
            result.question, result.phrase = m, clean
        return m.column

    # growth and year to date
    g = re.search(r"\b(yoy|year over year|year on year|yearly growth|annual growth|mom|month over month|month on month|"
                  r"monthly growth|ytd|year to date|growth)\b", p)
    if g:
        kind = "ytd" if g[1] in ("ytd", "year to date") else "mom_growth" if "month" in g[1] or g[1] == "mom" else "yoy_growth"
        if not profile.dates:
            return missing("it compares periods, and the data has no date column.")
        rest = re.sub(r"\b(yoy|mom|ytd|year over year|year on year|month over month|month on month|year to date|yearly|annual|"
                      r"monthly|growth|rate|change)\b", " ", p)
        rest = re.sub(r"\s+", " ", _FILLER.sub(" ", rest)).strip()
        base = parse_kpi(rest, book, show=False) if rest else KpiResult(name=book.main_metric())
        if not base.name:
            return base
        result.notes += base.notes
        short = re.sub(r"^Total ", "", base.name)
        tail = {"ytd": "YTD", "mom_growth": "MoM Growth", "yoy_growth": "YoY Growth"}[kind]
        fmt = "percent" if kind != "ytd" else next(m.format for m in book.items if m.name == base.name)
        return done(book.add(kpi(custom_name or f"{short} {tail}", kind, measure_a=base.name, format=fmt, show_card=show)))

    def tidy(c: ColumnProfile) -> str | None:
        """The user's wording as the name, unless it holds words that are not about this column."""
        extra = set(words(label).split()) - _LABEL_WORDS - VOCABULARY - {x + "s" for x in words(c.name).split()} - set(words(c.name).split())
        return None if extra or len(label.split()) > 5 else label

    if asks := sorted(set(p.split()) & _MODIFIERS - {w for c in profile.columns for w in words(c.name).split()}):
        if not re.search(r"\bnew hires?\b", p):
            result.problem = f"'{raw}' needs a rule for '{asks[0]}' that the data does not state."
            result.suggestion = "Use a KPI without that word, and add a filter that expresses the rule, such as a value limit."
            return result

    if made := _marketing(p, book, custom_name, show):
        return done(made)

    exact = resolve(re.sub(r"\s+", " ", _FILLER.sub(" ", p)).strip(), profile, numeric=True, overrides=book.overrides)

    if re.search(r"\bmargin\b", p) and exact.status != "exact":
        profit, rev = book.profit(), book.revenue()
        if not profit or not rev:
            lack = [n for n, v in (("profit column (or cost column)", profit), ("sales or revenue column", rev)) if not v]
            return missing("the data has no " + " and no ".join(lack) + ".")
        return done(book.add(kpi(custom_name or "Profit Margin", "ratio", measure_a=profit, measure_b=rev, format="percent", show_card=show)))

    if re.search(r"\b(average order value|avg order value|aov|average basket|basket size|average sales? per order)\b", p):
        rev, orders = book.revenue(), book.orders()
        if not rev:
            return missing("the data has no sales or revenue column.")
        if not orders:
            result.problem = f"'{raw}' cannot be calculated: the data has no order ID, so orders cannot be counted."
            result.suggestion = "You can use the average sales per row instead: ask for 'average sales'."
            return result
        return done(book.add(kpi(custom_name or label, "ratio", measure_a=rev, measure_b=orders, format="currency", show_card=show)))

    if re.search(r"\b(inventory|stock) value\b", p) and exact.status != "exact":
        q, c = profile.by_semantic("stock", numeric=True), profile.by_semantic("price", "cost", numeric=True)
        q = [x for x in q if "reorder" not in words(x.name)] or q
        if len(q) == 1 and c:
            return done(book.add(kpi(custom_name or label, "sum_product", column=q[0].name, column2=c[0].name, format="currency", show_card=show)))
        return missing("it needs one stock quantity column and one unit cost column.")

    r = re.fullmatch(r"(?:the )?(.+?) (?:rate|share|percentage|percent|pct)", p)
    if r and exact.status not in ("exact", "close"):
        m = resolve(_FILLER.sub(" ", r[1]).strip(), profile, numeric=False)
        c = profile.col(m.column)
        yes = next((v for v in c.values if v.lower() in _YES), None) if c and len(c.values) <= 5 else None
        if yes:
            total = book._headcount() if profile.by_semantic("salary") else book.rows()
            base = next(x for x in book.items if x.name == total)
            part = book.add(base.model_copy(update=dict(name=f"{title_case(words(c.name))} Count", filter_column=c.name,
                                                        filter_value=yes, show_card=False)))
            result.notes.append(f"'{raw}' counts rows where {c.name} is '{yes}'.")
            return done(book.add(kpi(custom_name or label, "ratio", measure_a=part, measure_b=total, format="percent", show_card=show)))

    per = re.fullmatch(r"(.+?) per (.+)", p)
    if per:
        a, b = parse_kpi(per[1], book, show=False), KpiResult()
        for wording in (f"total {per[2]}s", per[2] + "s"):  # "per click" with a Clicks column
            m = resolve(wording.replace("total ", ""), profile, numeric=True, overrides=book.overrides)
            if m.status == "exact" and profile.col(m.column).semantic != "id":
                b = KpiResult(name=book.aggregate(m.column, "SUM"))
                break
        if not b.name:
            b = parse_kpi("number of " + per[2], book, show=False)
        if a.name and b.name:
            result.notes += a.notes + b.notes
            fmt = next(m.format for m in book.items if m.name == a.name)
            return done(book.add(kpi(custom_name or label, "ratio", measure_a=a.name, measure_b=b.name,
                                     format="number" if fmt == "integer" else fmt, show_card=show)))
        return a if not a.name else b

    if re.search(r"\b(headcount|head count|total employees|number of employees|employee count|"
                 r"(new )?hires|hiring|joiners)\b", p) and (profile.by_semantic("salary") or "head" in p or "employee" in p):
        ids = [c for c in profile.by_semantic("id") if re.search(r"\b(employee|emp|staff)\b", words(c.name))]
        name = custom_name or label
        if re.search(r"\b(hires|hiring|joiners)\b", p):
            result.notes.append(f"'{raw}' counts employees by their start date.")
        return done(book.aggregate(ids[0].name, "DISTINCTCOUNT", name, show) if ids else book.rows(name, show))

    if re.search(r"\b(records?|rows?)\b", p) and exact.status != "exact":
        return done(book.rows(custom_name or label, show))

    counting = bool(_COUNT.search(p))
    agg = next((a for a, rx in _AGG_WORDS if re.search(rx, p)), None)
    body = _COUNT.sub(" ", p)
    for _, rx in _AGG_WORDS:
        body = re.sub(rx, " ", body)
    body = re.sub(r"\s+", " ", _FILLER.sub(" ", body)).strip()
    if not body:
        return missing("no column or metric is named.")

    if not counting:
        col = column(body)
        if result.question:
            return result
        if col:
            c = profile.col(col)
            use = agg or ("AVERAGE" if c.semantic in _AVERAGE_BY_DEFAULT else "SUM")
            if c.semantic == "id":
                use = "DISTINCTCOUNT"
            name = custom_name or (tidy(c) if agg or len(label.split()) > 1 and c.name.lower() != label.lower() else None)
            return done(book.aggregate(col, use, name, show))
        singular = body.rstrip("s")
        if singular in ("revenue", "sale", "turnover") and agg in (None, "SUM") and (name := book.revenue(custom_name or label, show)):
            result.notes.append("There is no revenue column, so quantity × price is used.")
            return done(name)
        if singular in ("profit", "gross profit", "net profit") and agg in (None, "SUM") and (name := book.profit(custom_name or label, show)):
            result.notes.append("There is no profit column, so sales minus cost is used.")
            return done(name)
        if agg not in (None, "SUM"):
            return missing(f"no number column matches '{body}'.")

    # "total customers", "number of products", "orders"
    if re.fullmatch(r"(orders?|transactions?|invoices?)", body) and (name := book.orders(custom_name or label, show)):
        return done(name)
    ids = [c for c in profile.by_semantic("id") if body.rstrip("s") in words(c.name)]
    col = ids[0].name if len(ids) == 1 else column(body, numeric=False)
    if result.question:
        return result
    if col:
        c = profile.col(col)
        if c.dtype != "date":
            return done(book.aggregate(col, "DISTINCTCOUNT", custom_name or (tidy(c) if counting or agg else None), show))
    return missing(f"no column matches '{body}'.")
