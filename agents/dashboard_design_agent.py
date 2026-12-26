"""Dashboard Design Agent: theme, layout template and slicers."""
from __future__ import annotations

import re

from agents.column_resolver import resolve
from agents.data_profiler import DatasetProfile, words
from agents.drafts import DraftLayout, DraftSlicer, DraftTheme

COLOURS = {"emerald": "#00D995", "green": "#22B573", "teal": "#14B8A6", "blue": "#3B82F6", "navy": "#2F5FB3", "sky": "#38BDF8",
           "purple": "#A78BFA", "violet": "#8B5CF6", "pink": "#EC4899", "red": "#EF4444", "orange": "#F97316", "amber": "#F5A524",
           "gold": "#E0B040", "yellow": "#EAB308", "cyan": "#22D3EE", "grey": "#94A3B8", "gray": "#94A3B8", "indigo": "#6366F1",
           "maroon": "#B0374B", "brown": "#B07B4F", "turquoise": "#2DD4BF", "lime": "#84CC16"}
THEME_WORDS = re.compile(r"\b(themes?|colou?rs?|palettes?|styl(e|ing)|highlights?|dark|light|black|white|background|accents?|look)\b|#[0-9a-f]{6}", re.I)
_TEMPLATES = [("sales", r"\b(sales|revenue|orders?|retail|store)\b"), ("financial", r"\b(financ\w*|p&l|profit and loss|budget|expenses?|accounting)\b"),
              ("marketing", r"\b(marketing|campaigns?|ads?|advertising|leads?|clicks|seo|social media)\b"),
              ("hr", r"\b(hr|human resources?|employees?|attrition|workforce|headcount|people analytics|salary|recruitment)\b"),
              ("inventory", r"\b(inventory|stock|warehouse|reorder)\b"), ("customer", r"\b(customer (analytics|dashboard|insights?|behaviou?r|segmentation)|churn|crm)\b"),
              ("operations", r"\b(operations?|operational|logistics|delivery|production|supply chain|manufacturing|tickets?)\b"),
              ("executive", r"\b(executive|management|leadership|ceo|board)\b")]


def detect_domain(profile: DatasetProfile) -> str:
    """The business area, judged from the columns that are really there."""
    names = " ".join(words(c.name) for c in profile.columns)
    sem = {c.semantic for c in profile.columns}
    if "salary" in sem or re.search(r"\b(employee|attrition|hire|tenure|department)\b", names):
        return "hr"
    if re.search(r"\b(campaign|impressions|clicks|leads|conversions|ad spend)\b", names):
        return "marketing"
    if "stock" in sem:
        return "inventory"
    if "revenue" in sem and re.search(r"\b(order|product|region|customer|quantity|store)\b", names):
        return "sales"
    if {"cost", "budget"} & sem or re.search(r"\b(account|ledger|expense)\b", names):
        return "financial"
    if re.search(r"\b(ticket|delivery|shipment|machine|downtime)\b", names):
        return "operations"
    return "customer" if "customer" in sem else "general"


def template_for(text: str, fallback: str = "executive") -> str:
    return next((t for t, rx in _TEMPLATES if re.search(rx, text.lower())), fallback)


def parse_theme(text: str) -> DraftTheme | None:
    """'dark green and black', 'light theme with #1F6FEB accents', 'purple style'."""
    t = text.lower()
    hexes = re.findall(r"#[0-9a-f]{6}", t)
    colours = [c for c in re.findall(r"\b[a-z]+\b", t) if c in COLOURS]
    light = bool(re.search(r"\b(light|white|bright)\b", t)) and not re.search(r"\b(black|dark)\b", t)
    dark = bool(re.search(r"\b(dark|black|night)\b", t))
    if not (hexes or colours or light or dark):
        return None
    mode = "light" if light else "dark"
    if hexes:
        accent = hexes[0]
        bg = hexes[1] if len(hexes) > 1 else None
        return DraftTheme(preset="Custom", accent=accent, background=bg, mode=mode)
    if "emerald" in colours or "green" in colours or not colours:
        return DraftTheme(preset="Light Emerald" if mode == "light" else "Dark Emerald", accent=None, background=None, mode=mode)
    first = colours[0]
    preset = {"blue": "Blue", "navy": "Blue", "purple": "Purple", "violet": "Purple", "amber": "Amber", "gold": "Amber", "orange": "Amber"}.get(first)
    name = f"{mode.capitalize()} {preset}"
    if preset and name in ("Dark Blue", "Light Blue", "Dark Purple", "Dark Amber"):
        return DraftTheme(preset=name, accent=None, background=None, mode=mode)
    return DraftTheme(preset="Custom", accent=COLOURS[first], background=None, mode=mode)


def parse_layout(text: str, profile: DatasetProfile, domain: str) -> DraftLayout:
    t = text.lower()
    left = bool(re.search(r"\b(slicers?|filters?)\b[^.]*\b(left|side ?bar|side)\b|\b(left|side)( side)?\b[^.]*\b(slicers?|filters?)\b", t))
    no_table = bool(re.search(r"\b(no|without( a)?|skip( the)?|remove( the)?) (detail(ed|s)? |data )?table\b", t))
    template = template_for(t, domain if domain != "general" else "executive")
    return DraftLayout(template=template, slicer_position="left" if left else "top",
                       compact_kpis=bool(re.search(r"\bcompact\b|\bsmall(er)? (kpi )?cards?\b", t)), detail_table=not no_table, detail_columns=[])


def parse_slicer(item: str, profile: DatasetProfile, date_column: str | None, overrides: dict[str, str] | None = None):
    """(slicer or None, Match). Words such as 'year' go to the date column."""
    t = re.sub(r"\b(slicers?|filters?|a|an|the|for|on|by|add|multi|single|select|dropdown|drop down|range|using|to|include)\b", " ", words(item))
    t = re.sub(r"\s+", " ", t).strip()
    low = item.lower()
    mode = "single" if "single" in low else "range" if re.search(r"\brange|between\b", low) else "multi"
    part = {"year": "year", "years": "year", "month": "month", "months": "month", "quarter": "quarter", "quarters": "quarter",
            "date": "date", "dates": "date", "time": "date", "time period": "date", "period": "date"}.get(t)
    if part and not profile.col(t):
        if not date_column:
            return None, None
        return DraftSlicer(column=date_column, date_part=part, mode="range" if part == "date" else mode, default_values=[]), None
    m = resolve(t, profile, overrides=overrides)
    if not m.ok:
        return None, m
    c = profile.col(m.column)
    if c.dtype == "date":
        return DraftSlicer(column=c.name, date_part="date", mode="range", default_values=[]), m
    if c.is_numeric and c.unique > 30:
        mode = "range"
    return DraftSlicer(column=c.name, date_part=None, mode=mode, default_values=[]), m


def recommend_slicers(profile: DatasetProfile, date_column: str | None, limit: int = 4) -> list[DraftSlicer]:
    out = []
    if date_column:
        span = profile.col(date_column)
        several = span.date_min[:4] != span.date_max[:4]
        out.append(DraftSlicer(column=date_column, date_part="year" if several else "month", mode="multi", default_values=[]))
    order = {"geography": 0, "product": 1, "department": 1, "customer": 2, "channel": 3, "status": 4}
    dims = sorted((c for c in profile.dimensions if 2 <= c.unique <= 60 and not c.personal and c.semantic != "time"),
                  key=lambda c: (order.get(c.semantic, 5), c.unique))
    seen: set[str] = set()
    for c in dims:  # one slicer per kind of dimension first
        if c.semantic not in seen and len(out) < limit:
            seen.add(c.semantic)
            out.append(DraftSlicer(column=c.name, date_part=None, mode="multi", default_values=[]))
    return out
