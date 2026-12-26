"""Write DAX from a structured measure definition. Deterministic: the AI never types this DAX."""
from __future__ import annotations

from dashboard.specification import DashboardSpec, MeasureSpec

CALENDAR = "Calendar"


def table_ref(table: str) -> str:
    return "'" + table.replace("'", "''") + "'"


def col_ref(table: str, column: str) -> str:
    return f"{table_ref(table)}[{column.replace(']', ']]')}]"


def m_ref(name: str) -> str:
    return f"[{name.replace(']', ']]')}]"


def dax_literal(value: str, dtype: str) -> str:
    if dtype in ("integer", "decimal"):
        return repr(float(value)) if "." in str(value) else str(int(float(value)))
    if dtype == "boolean":
        return "TRUE()" if str(value).strip().lower() in ("true", "1", "yes") else "FALSE()"
    if dtype == "date":
        y, m, d = str(value)[:10].split("-")
        return f"DATE({int(y)}, {int(m)}, {int(d)})"
    return '"' + str(value).replace('"', '""') + '"'


def generate_dax(m: MeasureSpec, spec: DashboardSpec, table: str, types: dict[str, str]) -> str:
    """The DAX for one measure. Raises ValueError when the definition is incomplete."""
    if m.custom_dax:
        return m.custom_dax.strip()
    t = table_ref(table)

    def need(value: str | None, what: str) -> str:
        if not value:
            raise ValueError(f"'{m.name}' needs {what}.")
        return value

    if m.kind == "aggregate":
        agg = need(m.aggregation, "an aggregation")
        body = f"{agg}({col_ref(table, need(m.column, 'a column'))})"
    elif m.kind == "row_count":
        body = f"COUNTROWS({t})"
    elif m.kind == "sum_product":
        a, b = col_ref(table, need(m.column, "a column")), col_ref(table, need(m.column2, "a second column"))
        body = f"SUMX({t}, {a} * {b})"
    elif m.kind == "ratio":
        return f"DIVIDE({m_ref(need(m.measure_a, 'a numerator'))}, {m_ref(need(m.measure_b, 'a denominator'))}, 0)"
    elif m.kind == "difference":
        return f"{m_ref(need(m.measure_a, 'a first measure'))} - {m_ref(need(m.measure_b, 'a second measure'))}"
    elif m.kind in ("yoy_growth", "mom_growth", "ytd"):
        base, date = m_ref(need(m.measure_a, "a base measure")), col_ref(table, need(spec.date_column, "a date column"))
        cal = f"{table_ref(CALENDAR)}[Date]"

        def between(start: str, end: str) -> str:
            return f"CALCULATE({base}, FILTER(ALL({table_ref(CALENDAR)}), {cal} >= {start} && {cal} <= {end}))"

        if m.kind == "ytd":
            return (f"VAR LatestDate = MAX({date})\nVAR YearStart = DATE(YEAR(LatestDate), 1, 1)\nRETURN\n"
                    f"    {between('YearStart', 'LatestDate')}")
        if m.kind == "yoy_growth":
            head = (f"VAR LatestDate = MAX({date})\nVAR PeriodStart = DATE(YEAR(LatestDate), 1, 1)\n"
                    "VAR PrevStart = EDATE(PeriodStart, -12)\nVAR PrevEnd = EDATE(LatestDate, -12)\n")
        else:
            head = (f"VAR LatestDate = MAX({date})\nVAR PeriodStart = DATE(YEAR(LatestDate), MONTH(LatestDate), 1)\n"
                    "VAR PrevStart = EDATE(PeriodStart, -1)\n"
                    "VAR PrevEnd = IF(LatestDate = EOMONTH(LatestDate, 0), EOMONTH(LatestDate, -1), EDATE(LatestDate, -1))\n")
        return (head + f"VAR CurrentValue = {between('PeriodStart', 'LatestDate')}\n"
                f"VAR PreviousValue = {between('PrevStart', 'PrevEnd')}\n"
                "RETURN\n    IF(NOT ISBLANK(PreviousValue), DIVIDE(CurrentValue - PreviousValue, PreviousValue))")
    else:
        raise ValueError(f"'{m.name}' has no DAX yet.")

    if m.filter_column:
        ctype = types.get(m.filter_column, "text")
        cond = f"{col_ref(table, m.filter_column)} = {dax_literal(need(m.filter_value, 'a filter value'), ctype)}"
        return f"CALCULATE({body}, KEEPFILTERS({cond}))"
    return body


_AGG_WORDS = {"SUM": "Adds up", "AVERAGE": "Averages", "MIN": "Finds the smallest value of",
              "MAX": "Finds the largest value of", "MEDIAN": "Finds the middle value of",
              "COUNT": "Counts the filled-in values of", "DISTINCTCOUNT": "Counts the different values of"}


def explain(m: MeasureSpec, spec: DashboardSpec, table: str) -> str:
    """One or two plain sentences on what the measure does."""
    if m.custom_dax:
        return m.explanation or "DAX written by hand. It is checked for valid tables, columns and functions."
    tail = f" Only rows where {m.filter_column} is '{m.filter_value}' are used." if m.filter_column else ""
    if m.kind == "aggregate":
        return f"{_AGG_WORDS.get(m.aggregation or 'SUM')} {m.column} in the rows left after filters.{tail}"
    if m.kind == "row_count":
        return f"Counts the rows of {table}.{tail}"
    if m.kind == "sum_product":
        return f"Multiplies {m.column} by {m.column2} on every row, then adds the results.{tail}"
    if m.kind == "ratio":
        return f"Divides {m.measure_a} by {m.measure_b}. DIVIDE returns 0 instead of an error when {m.measure_b} is zero."
    if m.kind == "difference":
        return f"Subtracts {m.measure_b} from {m.measure_a}."
    if m.kind == "ytd":
        return f"{m.measure_a} from 1 January up to the latest date in the selection."
    if m.kind == "yoy_growth":
        return (f"Compares {m.measure_a} in the latest year, up to the latest date, with the same days one year earlier. "
                "It is blank when there is no earlier year.")
    if m.kind == "mom_growth":
        return (f"Compares {m.measure_a} in the latest month, up to the latest date, with the same days of the month before. "
                "It is blank when there is no earlier month.")
    return m.explanation


def format_string(m: MeasureSpec, symbol: str = "") -> str:
    if m.format == "percent":
        return "0.0%"
    if m.format == "integer":
        return "#,0"
    if m.format == "currency" and symbol:
        return f'"{symbol}"#,0' if symbol != "$" else r"\$#,0"
    return "#,0.##" if m.format == "number" else "#,0"


def dax_file(spec: DashboardSpec, table: str, types: dict[str, str]) -> str:
    """All measures as one commented .dax text file."""
    parts = [f"// DAX measures for: {spec.title}", f"// Table: {table}", ""]
    for m in spec.measures:
        parts += [f"// {explain(m, spec, table)}", f"{m.name} =", generate_dax(m, spec, table, types), ""]
    return "\n".join(parts)
