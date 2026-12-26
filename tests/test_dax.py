import pytest

from agents.dax_agent import MeasureBook, parse_kpi
from agents.validation_agent import types_of
from dashboard.measures import apply_filters, evaluate
from dashboard.specification import DashboardSpec, FilterSpec, MeasureSpec
from powerbi.dax_generator import generate_dax
from powerbi.validator import validate_dax

T = "Sales Data"


def dax_of(phrase, data):
    book = MeasureBook(data.profile)
    r = parse_kpi(phrase, book)
    assert r.name, r.problem
    spec = DashboardSpec(date_column="Order_Date", measures=[MeasureSpec(**m.model_dump()) for m in book.items])
    return generate_dax(spec.measure(r.name), spec, data.profile.table_name, data.types), spec, r.name


@pytest.mark.parametrize("phrase,expected", [
    ("Total Sales", "SUM('Sales Data'[Sales])"),
    ("average discount", "AVERAGE('Sales Data'[Discount])"),
    ("total orders", "DISTINCTCOUNT('Sales Data'[Order_ID])"),
    ("profit margin", "DIVIDE([Total Profit], [Total Sales], 0)"),
])
def test_simple_measures(sales, phrase, expected):
    assert dax_of(phrase, sales)[0] == expected


def test_growth_uses_the_calendar_and_divide(sales):
    dax, spec, name = dax_of("year over year sales growth", sales)
    assert "'Calendar'[Date]" in dax and "DIVIDE(" in dax
    assert not validate_dax(dax, T, sales.types, [m.name for m in spec.measures], True, name)


def test_numbers_match_pandas(sales):
    df = sales.df
    for phrase, want in {"total sales": df["Sales"].sum(), "profit margin": df["Profit"].sum() / df["Sales"].sum(), "total orders": df["Order_ID"].nunique()}.items():
        _, spec, name = dax_of(phrase, sales)
        assert evaluate(spec.measure(name), spec, df) == pytest.approx(want)


def test_yoy_compares_the_same_period(sales):
    _, spec, name = dax_of("year over year sales growth", sales)
    d, base = apply_filters(sales.df, [FilterSpec(column="Order_Date", date_part="year", values=["2024"])], "Order_Date")
    y = sales.df.groupby(sales.df["Order_Date"].dt.year)["Sales"].sum()
    assert evaluate(spec.measure(name), spec, d, base) == pytest.approx(y[2024] / y[2023] - 1)


@pytest.mark.parametrize("bad", [
    "SUM('Sales Data'[Nope])", "SUM('Other'[Sales])", "SUM('Sales Data'[Region])", "[Missing Measure] * 2", "SUM('Sales Data'[Sales]",
    "EVALUATE 'Sales Data'", "VAR LastDate = 1 RETURN LastDate", "EVIL('Sales Data'[Sales])", "", "[Me] + 1"])
def test_unsafe_or_wrong_dax_is_refused(sales, bad):
    assert validate_dax(bad, T, types_of(sales.profile), ["Total Sales", "Me"], True, "Me")


@pytest.mark.parametrize("good", [
    "SUMX('Sales Data', 'Sales Data'[Sales] - 'Sales Data'[Profit])",
    "VAR t = [Total Sales] RETURN IF(t > 0, t, BLANK())",
    "CALCULATE([Total Sales], 'Sales Data'[Region] = \"North\")"])
def test_good_dax_is_accepted(sales, good):
    assert validate_dax(good, T, types_of(sales.profile), ["Total Sales"], True, "New") == []


def test_impossible_kpis_are_explained(hr):
    for phrase in ("profit margin", "average order value", "customer lifetime value"):
        r = parse_kpi(phrase, MeasureBook(hr.profile))
        assert r.name is None and r.problem
