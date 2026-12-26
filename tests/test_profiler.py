import io

import pandas as pd
import pytest

from agents.data_profiler import quality_issues, suggest_columns
from tests.conftest import frame
from utils.excel_reader import FileReadError, combine_sheets, list_sheets, read_table


def test_sample_types(sales):
    t = sales.types
    assert t["Order_Date"] == "date" and t["Sales"] == "decimal" and t["Region"] == "category"
    assert sales.profile.n_rows == len(sales.df) == 9500


def test_any_column_names():
    raw = pd.DataFrame({"Umsatz (€)": ["€1.200,50"] * 0 + ["1200.5", "300", "n/a"], "Wann": ["2024-01-05", "2024-02-05", "2024-03-05"], "Ort": ["A", "B", "A"]})
    d = frame(raw)
    assert set(d.types.values()) >= {"date"} and d.df.shape == (3, 3)
    assert d.df.isna().sum().sum() == 1


def test_original_is_not_changed():
    raw = pd.DataFrame({" Name ": [" a", "b "], "Amount": ["1", "x"]})
    before = raw.copy(deep=True)
    frame(raw)
    pd.testing.assert_frame_equal(raw, before)


def test_user_can_rename_and_retype():
    from utils.data_cleaner import prepare
    raw = pd.DataFrame({"a": ["001", "002"], "b": ["1", "2"]})
    cols = suggest_columns(raw)
    cols["name"], cols["type"] = ["Code", "Units"], ["text", "integer"]
    d = prepare(raw, cols, "x.csv")
    assert list(d.df["Code"]) == ["001", "002"] and d.df["Units"].sum() == 3


def test_quality_findings():
    raw = pd.DataFrame({"Region": ["North", "north", "South", None], "Sales": [1, 1, 2, 3]})
    raw = pd.concat([raw, raw.tail(1)], ignore_index=True)
    d = frame(raw)
    text = " ".join(i["issue"] for i in quality_issues(d.profile, d.df))
    assert d.profile.duplicate_rows == 1 and "duplicate" in text and "Blank" in text


def test_sheets_stack_join_and_refuse():
    a = pd.DataFrame({"ID": [1, 2], "V": [3, 4]})
    assert len(combine_sheets({"x": a, "y": a})[0]) == 4
    look = pd.DataFrame({"ID": [1, 2], "Name": ["p", "q"]})
    joined = combine_sheets({"x": pd.concat([a, a]), "y": look})[0]
    assert len(joined) == 4 and "Name" in joined
    with pytest.raises(FileReadError):
        combine_sheets({"x": a, "y": pd.DataFrame({"Other": [1]})})


@pytest.mark.parametrize("name,data", [("a.txt", b"x"), ("a.csv", b""), ("a.xlsx", b"not a workbook")])
def test_bad_files(name, data):
    with pytest.raises(FileReadError):
        list_sheets(name, data) or read_table(name, data)


def test_xlsx_round_trip():
    buf = io.BytesIO()
    pd.DataFrame({"A": [1, 2]}).to_excel(buf, index=False)
    assert len(read_table("a.xlsx", buf.getvalue(), "Sheet1")) == 2
