import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from agents.business_intelligence_agent import offline_draft  # noqa: E402
from agents.data_profiler import suggest_columns  # noqa: E402
from agents.prompt_parser_agent import offline_parse  # noqa: E402
from agents.validation_agent import build_spec  # noqa: E402
from utils.data_cleaner import prepare  # noqa: E402
from utils.excel_reader import list_sheets, read_table  # noqa: E402

FINAL_PROMPT = ("Build me a professional sales dashboard with total revenue, profit margin, monthly sales trend, regional performance, "
                "top 10 products, and slicers for year, region and category. Use a black and emerald green theme.")
LONG_PROMPT = """Create a professional sales performance dashboard using a dark green and black theme.
I want these KPIs:

* Total Sales
* Total Profit
* Total Orders
* Average Order Value
* Profit Margin

Create these charts:

* Monthly sales trend as a line chart.
* Sales by category as a horizontal bar chart.
* Profit by region as a donut chart.
* Top 10 products by revenue.

Add slicers for:

* Year
* Region
* Product Category.

Place KPI cards at the top, charts in the middle and a detailed sales table at the bottom.
Use an executive dashboard style with green highlights."""


def frame(raw: pd.DataFrame, name: str = "Test.xlsx", **kw):
    return prepare(raw, suggest_columns(raw), name, **kw)


def sample(name: str):
    data = (config.SAMPLES_DIR / name).read_bytes()
    sheets = list_sheets(name, data)
    return prepare(raw := read_table(name, data, sheets[0] if sheets else None), suggest_columns(raw), name)


def plan(prompt: str, data):
    draft, issues = offline_parse(prompt, data.profile)
    spec, more = build_spec(draft, data.profile)
    return spec, issues + more


def auto(data):
    return build_spec(offline_draft(data.profile), data.profile)[0]


@pytest.fixture(scope="session")
def sales():
    return sample("Sales_Data.xlsx")


@pytest.fixture(scope="session")
def hr():
    return sample("HR_Employees.csv")


@pytest.fixture(scope="session")
def inventory():
    return sample("Inventory.xlsx")


@pytest.fixture
def spec(sales):
    return plan(LONG_PROMPT, sales)[0]
