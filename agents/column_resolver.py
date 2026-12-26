"""Match words in a request to real columns, and admit it when they do not match.

Every column named by the user or the AI passes through here. A match is exact, a clear
wording variation, or a listed synonym (which is reported as an assumption). Anything else
is 'missing' or 'ambiguous'; an unrelated column is never substituted.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from agents.data_profiler import ColumnProfile, DatasetProfile, words

# concept -> words that may be used for it. Only used when the words do not name a column.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "revenue": ("revenue", "sales", "sale", "turnover", "income", "amount", "sales amount", "total sales", "sales value", "gmv", "earnings"),
    "profit": ("profit", "earnings", "net profit", "gross profit"),
    "cost": ("cost", "expense", "expenses", "spend", "spending", "cogs", "costs"),
    "quantity": ("quantity", "qty", "units", "units sold", "volume", "items sold"),
    "price": ("price", "unit price", "selling price"),
    "salary": ("salary", "pay", "wage", "compensation", "ctc", "payroll"),
    "stock": ("stock", "inventory", "stock level", "on hand", "inventory level"),
    "rating": ("rating", "performance", "score", "performance rating", "satisfaction"),
    "age": ("age", "tenure", "experience"),
    "rate": ("discount", "rate"),
}
_DIM_SYNONYMS: list[set[str]] = [
    {"region", "regional", "territory", "zone", "area"}, {"location", "office", "city", "place"},
    {"category", "product category", "item category", "type"}, {"product", "products", "item", "items", "product name"},
    {"customer", "customers", "client", "clients", "customer name", "buyer"},
    {"segment", "customer segment", "segmentation", "customer segmentation"},
    {"department", "dept", "team", "division", "departments"}, {"channel", "sales channel", "source", "platform"},
    {"date", "order date", "month", "monthly", "time", "day", "year"}, {"state", "province"}, {"country", "nation"},
    {"employee", "employees", "staff"}, {"order", "orders", "order id", "invoice", "transaction", "order number"},
    {"gender", "sex"}, {"salesperson", "sales rep", "rep", "agent", "seller"}, {"warehouse", "store", "branch", "depot"},
    {"attrition", "turnover status", "left company"},
]

# Every word that names a concept, for telling "Net Sales Total" from "how my sales are doing".
VOCABULARY = {w for terms in [*SYNONYMS.values(), *_DIM_SYNONYMS] for t in terms for w in t.split()}


@dataclass
class Match:
    status: str  # exact, close, synonym, ambiguous, missing
    column: str | None = None
    options: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.column is not None


def _singular(w: str) -> str:
    parts = []
    for p in w.split():
        if p.endswith("ies") and len(p) > 4:
            p = p[:-3] + "y"
        elif p.endswith("s") and not p.endswith(("ss", "us", "is")) and len(p) > 3:
            p = p[:-1]
        parts.append(p)
    return " ".join(parts)


def resolve(phrase: str | None, profile: DatasetProfile, *, numeric: bool | None = None,
            overrides: dict[str, str] | None = None) -> Match:
    """Find the column a phrase means. numeric=True keeps number columns only, False the rest."""
    if not phrase or not phrase.strip():
        return Match("missing")
    if overrides and (chosen := overrides.get(phrase.strip().lower())) and profile.col(chosen):
        return Match("exact", profile.col(chosen).name)
    if c := profile.col(phrase.strip()):  # the literal column name always wins
        return Match("exact", c.name)

    pool = [c for c in profile.columns if numeric is None or c.is_numeric == numeric]
    w = _singular(words(phrase))
    named = {c.name: _singular(words(c.name)) for c in pool}

    same = [n for n, v in named.items() if v == w]
    if len(same) == 1:
        return Match("exact", same[0])
    if len(same) > 1:
        return Match("ambiguous", options=same)

    # "category" -> "Product Category", "sales" -> "Net Sales": all the words are in the name.
    ask = set(w.split())
    inside = [n for n, v in named.items() if ask and ask <= set(v.split())]
    # "customer region" -> "Region": the whole column name is in the phrase.
    around = [n for n, v in named.items() if set(v.split()) and set(v.split()) <= ask]
    for hits in (inside, around):
        if len(hits) == 1:
            return Match("close", hits[0])
        if len(hits) > 1:
            best = _prefer(hits, w, profile)
            return Match("close", best) if best else Match("ambiguous", options=hits)

    typo = [n for n, v in named.items() if len(w) >= 5 and fuzz.ratio(v, w) >= 88]
    if len(typo) == 1:
        return Match("close", typo[0])

    syn = _by_synonym(w, pool, named)
    if len(syn) == 1:
        return Match("synonym", syn[0])
    if len(syn) > 1:
        best = _prefer(syn, w, profile)
        return Match("synonym", best) if best else Match("ambiguous", options=syn)
    return Match("missing", options=suggest(profile, numeric))


def _prefer(hits: list[str], w: str, profile: DatasetProfile) -> str | None:
    """Break a tie only for a reason a person would accept."""
    cols = [profile.col(h) for h in hits]
    # "Product" should mean 'Product Name' and not 'Product ID' or 'Product Category'.
    starts = [c for c in cols if _singular(words(c.name)) in (w + " name", w + " title")]
    if len(starts) == 1:
        return starts[0].name
    no_ids = [c for c in cols if c.semantic != "id"]
    if len(no_ids) == 1 and "id" not in w.split():
        return no_ids[0].name
    return None


def _by_synonym(w: str, pool: list[ColumnProfile], named: dict[str, str]) -> list[str]:
    for concept, terms in SYNONYMS.items():
        if w in {_singular(t) for t in terms}:
            hits = [c.name for c in pool if c.is_numeric and c.semantic == concept]
            if hits:
                return hits
    for group in _DIM_SYNONYMS:
        g = {_singular(t) for t in group}
        if w in g:
            hits = [c.name for c in pool if not c.is_numeric and (named[c.name] in g or g & set(named[c.name].split()))]
            if hits:
                return hits
    return []


def suggest(profile: DatasetProfile, numeric: bool | None) -> list[str]:
    if numeric:
        return [c.name for c in profile.numerics if c.semantic not in ("id", "time")][:6]
    if numeric is False:
        return [c.name for c in profile.dimensions][:6]
    return [c.name for c in profile.columns][:6]
