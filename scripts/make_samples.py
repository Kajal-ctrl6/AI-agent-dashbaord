"""Create the sample datasets in data/samples. Invented data, fixed random seed."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parents[1] / "data" / "samples"


def sales(n: int = 9500) -> pd.DataFrame:
    r = np.random.default_rng(7)
    products = {
        "Technology": [("Laptop Pro 14", 1150), ("Wireless Headset", 95), ("4K Monitor", 380), ("Mechanical Keyboard", 85), ("Tablet Air", 520)],
        "Furniture": [("Ergo Chair", 290), ("Standing Desk", 540), ("Bookcase Oak", 210), ("Filing Cabinet", 160)],
        "Office Supplies": [("Paper Box A4", 32), ("Gel Pens Pack", 12), ("Label Maker", 48), ("Desk Organizer", 24), ("Notebook Set", 18)],
    }
    flat = [(c, p, v) for c, ps in products.items() for p, v in ps]
    days = pd.date_range("2023-01-01", "2025-11-30")
    w = np.array([(1 + 0.18 * (d.year - 2023)) * (1.5 if d.month in (11, 12) else 0.85 if d.month in (1, 2) else 1) for d in days])
    dates = np.sort(r.choice(len(days), n, p=w / w.sum()))
    pick = r.choice(len(flat), n, p=(lambda a: a / a.sum())(np.array([3, 5, 3, 4, 3, 3, 2, 2, 2, 6, 7, 3, 4, 5.0])))
    qty = r.integers(1, 9, n)
    disc = r.choice([0, 0.05, 0.1, 0.2], n, p=[0.55, 0.2, 0.15, 0.1])
    price = np.array([flat[i][2] for i in pick]) * r.normal(1, 0.04, n)
    amount = np.round(price * qty * (1 - disc), 2)
    margin = np.array([{"Technology": .19, "Furniture": .13, "Office Supplies": .31}[flat[i][0]] for i in pick])
    order = np.cumsum(r.random(n) > 0.35) + 100000
    df = pd.DataFrame({
        "Order_ID": [f"ORD-{o}" for o in order], "Order_Date": days[dates],
        "Customer_Name": [f"Customer {i:03d}" for i in r.integers(1, 421, n)],
        "Segment": r.choice(["Consumer", "Corporate", "Home Office"], n, p=[.52, .3, .18]),
        "Region": r.choice(["North", "South", "East", "West"], n, p=[.29, .21, .18, .32]),
        "Product_Category": [flat[i][0] for i in pick], "Product": [flat[i][1] for i in pick],
        "Sales_Channel": r.choice(["Online", "Retail", "Partner"], n, p=[.55, .3, .15]),
        "Quantity": qty, "Discount": disc, "Sales": amount,
        "Profit": np.round(amount * (margin - disc * 0.6 + r.normal(0, 0.05, n)), 2),
    })
    df.loc[r.choice(n, 40, replace=False), "Segment"] = None
    return df


def hr(n: int = 1200) -> pd.DataFrame:
    r = np.random.default_rng(11)
    dept = r.choice(["Engineering", "Sales", "Finance", "HR", "Operations", "Marketing"], n, p=[.3, .22, .1, .07, .2, .11])
    base = {"Engineering": 92, "Sales": 71, "Finance": 80, "HR": 62, "Operations": 58, "Marketing": 66}
    tenure = np.round(r.gamma(2.2, 2.1, n), 1)
    left = r.random(n) < np.clip(0.3 - tenure * 0.03, 0.05, 0.4)
    hire = pd.Timestamp("2025-10-31") - pd.to_timedelta((tenure * 365).astype(int), unit="D")
    return pd.DataFrame({
        "Employee ID": [f"E{i:05d}" for i in range(1, n + 1)], "Hire Date": hire, "Department": dept,
        "Gender": r.choice(["Female", "Male", "Non-binary"], n, p=[.47, .5, .03]),
        "Location": r.choice(["Mumbai", "Pune", "Bengaluru", "Delhi"], n),
        "Age": r.integers(21, 60, n), "Tenure Years": tenure,
        "Annual Salary": [f"₹{int(base[d] * 10000 * s):,}" for d, s in zip(dept, r.normal(1, .18, n).clip(.5, 1.8))],
        "Performance Rating": r.choice([1, 2, 3, 4, 5], n, p=[.04, .1, .41, .33, .12]),
        "Attrition": np.where(left, "Yes", "No"),
    })


def inventory(n: int = 300) -> pd.DataFrame:
    """No dates at all: time charts must not appear."""
    r = np.random.default_rng(3)
    return pd.DataFrame({
        "SKU": [f"SKU-{i:04d}" for i in range(n)], "Item": [f"Item {i:03d}" for i in range(n)],
        "Warehouse": r.choice(["Nagpur", "Surat", "Chennai"], n), "Category": r.choice(["Tools", "Paint", "Electrical", "Plumbing"], n),
        "Stock Qty": r.integers(0, 900, n), "Reorder Level": r.integers(50, 200, n), "Unit Cost": np.round(r.gamma(2, 18, n), 2),
    })


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    sales().to_excel(OUT / "Sales_Data.xlsx", index=False)
    h = hr()
    h["Hire Date"] = h["Hire Date"].dt.strftime("%d/%m/%Y")
    h.to_csv(OUT / "HR_Employees.csv", index=False, encoding="utf-8-sig")
    inventory().to_excel(OUT / "Inventory.xlsx", index=False)
    print("Samples written to", OUT, file=sys.stderr)
