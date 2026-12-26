import pandas as pd
import pytest

from agents.prompt_parser_agent import offline_parse, parse_prompt
from agents.validation_agent import build_spec, spec_problems
from dashboard.measures import evaluate
from tests.conftest import FINAL_PROMPT, LONG_PROMPT, auto, frame, plan
from utils.llm_client import LLMError


def kinds(spec):
    return [(c.chart_type, c.dimension, c.top_n) for c in spec.charts]


def test_final_goal_prompt(sales):
    spec, issues = plan(FINAL_PROMPT, sales)
    assert [m.name for m in spec.kpis] == ["Total Revenue", "Profit Margin"]
    assert kinds(spec) == [("line", "Order_Date", None), ("bar", "Region", None), ("bar", "Product", 10)]
    assert [s.label for s in spec.slicers] == ["Year", "Region", "Product Category"]
    assert spec.theme.name == "Dark Emerald" and not spec.layout.detail_table
    assert not [i for i in issues if i.level in ("warning", "question")]


def test_long_prompt(sales):
    spec, _ = plan(LONG_PROMPT, sales)
    assert len(spec.kpis) == 5 and spec.title == "Sales Performance Dashboard"
    assert kinds(spec)[:4] == [("line", "Order_Date", None), ("bar", "Product_Category", None), ("donut", "Region", None), ("bar", "Product", 10)]
    assert spec.charts[-1].chart_type == "table" and spec.layout.detail_table
    assert not spec_problems(spec, sales.profile)


def test_missing_things_are_explained_not_replaced(sales):
    spec, issues = plan("KPIs: Total Sales, customer satisfaction\nCharts: sales by country", sales)
    assert [m.name for m in spec.kpis] == ["Total Sales"]
    text = " ".join(i.message for i in issues if i.level == "warning")
    assert "satisfaction" in text and "country" in text
    assert all(i.suggestion for i in issues if i.level == "warning")


def test_ambiguous_column_asks_and_answer_is_used():
    raw = pd.DataFrame({"Date": pd.date_range("2024-01-01", periods=40), "Gross Sales": range(100, 140), "Net Sales": range(90, 130), "Region": ["A", "B"] * 20})
    d = frame(raw)
    _, issues = offline_parse("KPIs: total sales", d.profile)
    q = next(i for i in issues if i.level == "question")
    assert set(q.options) == {"Gross Sales", "Net Sales"}
    draft, issues = offline_parse("KPIs: total sales", d.profile, {q.phrase: "Net Sales"})
    spec, _ = build_spec(draft, d.profile)
    assert any(m.column == "Net Sales" for m in spec.measures) and not any(i.level == "question" for i in issues)


def test_nonsense_still_gives_a_working_plan(sales):
    spec, issues = plan("asdf qwerty zxcv", sales)
    assert spec.kpis and spec.charts and any("asdf" in i.message for i in issues)
    assert not spec_problems(spec, sales.profile)


def test_filters_layout_and_theme(hr):
    spec, _ = plan("HR dashboard with headcount and hires over time. Slicers on the left for department. Light blue theme. Only show Mumbai and Pune.", hr)
    assert spec.filters[0].column == "Location" and set(spec.filters[0].values) == {"Mumbai", "Pune"}
    assert spec.layout.slicer_position == "left" and spec.theme.name == "Light Blue"
    assert spec.charts[0].title == "New Hires by Month"


def test_automatic_mode_on_every_sample(sales, hr, inventory):
    for d in (sales, hr, inventory):
        spec = auto(d)
        assert spec.kpis and len(spec.charts) >= 2 and spec.slicers and not spec_problems(spec, d.profile)


def test_data_without_dates_or_numbers():
    d = frame(pd.DataFrame({"City": ["A", "B", "A", "C"] * 5, "Status": ["Open", "Closed"] * 10}))
    spec = auto(d)
    assert spec.date_column is None and not spec_problems(spec, d.profile)


class _Down:
    def parse(self, *_):
        raise LLMError("the service took too long to answer")


def test_ai_failure_falls_back(sales):
    draft, issues, source = parse_prompt(FINAL_PROMPT, sales.profile, _Down(), None)
    assert source == "built-in parser" and draft.kpis and "too long" in issues[0].message


class _Fake:
    """An AI that answers with one good item and several that do not fit the data."""
    def __init__(self, draft):
        self.draft, self.seen = draft, ""

    def parse(self, instructions, text, schema):
        self.seen = text
        return self.draft


def test_ai_answers_are_checked(sales):
    from agents.drafts import chart, kpi
    draft, _ = offline_parse(FINAL_PROMPT, sales.profile)
    draft.kpis += [kpi("Ghost", aggregation="SUM", column="Nope"), kpi("Bad", aggregation="SUM", column="Region"),
                   kpi("Evil", "custom", custom_dax="EVALUATE 'Sales Data'")]
    draft.charts.append(chart("Ghost chart", "bar", dimension="Planet", measures=["Total Revenue"]))
    fake = _Fake(draft)
    got, _, source = parse_prompt(FINAL_PROMPT, sales.profile, fake, None)
    spec, issues = build_spec(got, sales.profile)
    assert source == "AI" and not {"Ghost", "Bad", "Evil"} & {m.name for m in spec.measures}
    assert len([i for i in issues if i.level == "warning"]) == 4 and len(spec.charts) == 3
    assert "Customer 011" not in fake.seen  # personal values stay on this computer


@pytest.mark.parametrize("text,kpis,charts", [
    ("Make an executive dashboard with 4 KPI cards (sales, profit, orders, discount) and a quarterly profit column chart",
     ["Total Sales", "Total Profit", "Orders", "Average Discount"], [("column", "Order_Date")]),
    ("I want to see how my sales are doing by region and month, which products sell best and who my top customers are",
     None, [("line", "Order_Date"), ("bar", "Product"), ("bar", "Customer_Name")]),
    ("Sales dashboard: total sales, sales growth yoy. Pie chart of sales by category, table of top 5 customers by sales. Filter by year.",
     ["Total Sales", "Sales YoY Growth"], [("pie", "Product_Category"), ("table", "Customer_Name")]),
])
def test_everyday_wording(sales, text, kpis, charts):
    spec, issues = plan(text, sales)
    assert [(c.chart_type, c.dimension) for c in spec.charts] == charts
    assert kpis is None or [m.name for m in spec.kpis] == kpis
    assert not [i for i in issues if i.level == "warning"]


def test_vague_rules_are_not_guessed(inventory):
    _, issues = plan("KPIs: low stock items", inventory)
    assert any("rule" in i.message for i in issues)


def test_marketing_ratios():
    raw = pd.DataFrame({"Campaign": ["A", "B"] * 20, "Date": pd.date_range("2025-01-01", periods=40), "Clicks": [100] * 40, "Conversions": [10] * 40,
                        "Ad Spend": [50] * 40, "Revenue": [150] * 40})
    d = frame(raw)
    spec, _ = plan("KPIs: conversion rate, ROI, cost per click", d)
    assert [round(evaluate(m, spec, d.df), 4) for m in spec.kpis] == [0.1, 2.0, 0.5]
