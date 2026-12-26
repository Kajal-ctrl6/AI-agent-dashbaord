"""Decide where everything goes. The preview and the Power BI page use the same result."""
from __future__ import annotations

from dataclasses import dataclass, field

from dashboard.specification import ChartSpec, DashboardSpec

PAGE_W = 1280
MARGIN = 16
GAP = 12


# How each layout style arranges charts: (charts per row, first chart gets its own wide row).
STYLES: dict[str, tuple[int, bool]] = {
    "executive": (2, True), "sales": (2, False), "financial": (3, True), "marketing": (3, False), "hr": (2, False),
    "operations": (3, False), "inventory": (2, False), "customer": (2, True), "custom": (2, False)}


@dataclass
class Box:
    kind: str  # title, slicer, kpi, chart
    ref: str  # slicer id, measure name or chart id
    x: float
    y: float
    w: float
    h: float


@dataclass
class PageLayout:
    width: int
    height: int
    boxes: list[Box] = field(default_factory=list)
    chart_rows: list[list[str]] = field(default_factory=list)
    kpi_rows: list[list[str]] = field(default_factory=list)

    def of(self, kind: str) -> list[Box]:
        return [b for b in self.boxes if b.kind == kind]


def _rows(charts: list[ChartSpec], template: str = "custom") -> list[list[ChartSpec]]:
    """Rows of charts. A chart set to full width always has its own row."""
    per_row, lead = STYLES.get(template, (2, False))
    halves = [c for c in charts if c.width == "half"]
    if len(halves) < 3:
        lead = False
    first = halves[0] if lead else None
    rows: list[list[ChartSpec]] = []
    run: list[ChartSpec] = []
    for c in charts:
        if c.width == "full" or c is first:
            rows += split_even(run, per_row) + [[c]]
            run = []
        else:
            run.append(c)
    return rows + split_even(run, per_row)


def _weight(c: ChartSpec) -> float:
    """Time charts get more room than round ones."""
    if c.chart_type in ("line", "area", "combo"):
        return 1.35
    if c.chart_type in ("donut", "pie", "gauge"):
        return 0.85
    return 1.0


def split_even(items: list, per_row: int) -> list[list]:
    """7 cards at most 5 per row become 4 + 3, not 5 + 2."""
    if not items:
        return []
    n_rows = -(-len(items) // per_row)
    base, extra = divmod(len(items), n_rows)
    out, i = [], 0
    for r in range(n_rows):
        size = base + (1 if r < extra else 0)
        out.append(items[i:i + size])
        i += size
    return out


def build_layout(spec: DashboardSpec) -> PageLayout:
    page = PageLayout(width=PAGE_W, height=720)
    left = MARGIN
    y = MARGIN
    inner_w = PAGE_W - 2 * MARGIN
    page.boxes.append(Box("title", "title", left, y, inner_w, 60))
    y += 60 + GAP

    slicers = spec.slicers
    if slicers and spec.layout.slicer_position == "top":
        for row in split_even(slicers, 6):
            w = (inner_w - GAP * (len(row) - 1)) / len(row)
            for i, s in enumerate(row):
                page.boxes.append(Box("slicer", s.id, left + i * (w + GAP), y, w, 72))
            y += 72 + GAP
    side_bottom = y
    if slicers and spec.layout.slicer_position == "left":
        side_w = 200
        sy = y
        for s in slicers:
            page.boxes.append(Box("slicer", s.id, left, sy, side_w, 76))
            sy += 76 + GAP
        side_bottom = sy
        left += side_w + GAP
        inner_w -= side_w + GAP

    kpi_h = 76 if spec.layout.compact_kpis else 100
    per_row = (8 if spec.layout.compact_kpis else 6) - (1 if spec.layout.slicer_position == "left" and slicers else 0)
    for row in split_even(spec.kpis, per_row):
        w = (inner_w - GAP * (len(row) - 1)) / len(row)
        for i, m in enumerate(row):
            page.boxes.append(Box("kpi", m.name, left + i * (w + GAP), y, w, kpi_h))
        page.kpi_rows.append([m.name for m in row])
        y += kpi_h + GAP

    for row in _rows(spec.charts, spec.layout.template):
        h = 240 if all(c.chart_type in ("table", "matrix") for c in row) else 310 if any((c.top_n or 0) > 8 for c in row) else 270
        total = sum(_weight(c) for c in row)
        x, usable = left, inner_w - GAP * (len(row) - 1)
        for c in row:
            w = usable * _weight(c) / total
            page.boxes.append(Box("chart", c.id, x, y, w, h))
            x += w + GAP
        page.chart_rows.append([c.id for c in row])
        y += h + GAP

    for b in page.boxes:
        b.x, b.y, b.w, b.h = (round(v, 2) for v in (b.x, b.y, b.w, b.h))
    page.height = int(max(720, y - GAP + MARGIN, side_bottom - GAP + MARGIN))
    return page
