import pytest

from agents.refinement_agent import refine
from agents.validation_agent import spec_problems
from dashboard.layout_engine import build_layout


@pytest.mark.parametrize("message,check", [
    ("Change the donut chart to a column chart", lambda s: s.charts[2].chart_type == "column"),
    ("Move slicers to the left side", lambda s: s.layout.slicer_position == "left"),
    ("Add a YoY growth KPI", lambda s: any(m.kind == "yoy_growth" and m.show_card for m in s.measures)),
    ("Change the theme to dark blue", lambda s: s.theme.name == "Dark Blue"),
    ("Show only the top 5 products", lambda s: s.charts[3].top_n == 5 and s.charts[3].title == "Top 5 Products by Sales"),
    ("Add a monthly profit trend", lambda s: any(c.chart_type == "line" and c.measures == ["Total Profit"] for c in s.charts)),
    ("Remove the pie chart", lambda s: not any(c.chart_type in ("pie", "donut") for c in s.charts)),
    ("Make the KPI cards more compact", lambda s: s.layout.compact_kpis),
    ("Add a customer segmentation chart", lambda s: any(c.dimension == "Segment" for c in s.charts)),
    ("only show North and South", lambda s: set(s.filters[0].values) == {"North", "South"}),
    ("rename total sales to Revenue Total", lambda s: s.measure("Revenue Total") and s.charts[0].measures == ["Revenue Total"]),
    ("delete total orders", lambda s: "Total Orders" not in [m.name for m in s.kpis]),
    ("remove the year slicer and add a slicer for sales channel", lambda s: [x.label for x in s.slicers] == ["Region", "Product Category", "Sales Channel"]),
    ("change title to My Report", lambda s: s.title == "My Report"),
])
def test_edits(spec, sales, message, check):
    before = spec.model_dump()
    r = refine(message, spec, sales.profile)
    assert check(r.spec), r
    assert r.changes and not spec_problems(r.spec, sales.profile)
    assert spec.model_dump() == before  # the old version is kept for undo


def test_earlier_choices_stay(spec, sales):
    r = refine("use a dark purple theme", refine("show only the top 5 products", spec, sales.profile).spec, sales.profile)
    assert r.spec.charts[3].top_n == 5 and r.spec.theme.name == "Dark Purple" and len(r.spec.charts) == len(spec.charts)


@pytest.mark.parametrize("message", ["blah blah", "change the sales trend to a donut", "add profit by planet", "remove the chart"])
def test_impossible_edits_explain_themselves(spec, sales, message):
    r = refine(message, spec, sales.profile)
    assert not r.changes and r.issues and r.spec.model_dump() == spec.model_dump()


def test_layout_has_no_overlaps(spec, sales):
    for text in ("move slicers to the left", "compact kpi cards", "use the executive layout", "use the financial layout"):
        page = build_layout(refine(text, spec, sales.profile).spec)
        for i, a in enumerate(page.boxes):
            assert a.x >= 0 and a.x + a.w <= page.width + 0.1 and a.y + a.h <= page.height
            for b in page.boxes[i + 1:]:
                assert a.x + a.w <= b.x + 0.1 or b.x + b.w <= a.x + 0.1 or a.y + a.h <= b.y + 0.1 or b.y + b.h <= a.y + 0.1
