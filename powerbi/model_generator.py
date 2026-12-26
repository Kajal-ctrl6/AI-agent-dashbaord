"""Write the semantic model as TMDL: tables, columns, DAX measures, calendar and relationship."""
from __future__ import annotations

import base64
import json
import re
import uuid
import zlib

import pandas as pd

import config
from dashboard.specification import DashboardSpec
from powerbi.dax_generator import CALENDAR, dax_literal, explain, format_string, generate_dax

_NS = uuid.UUID("5b0a4b8e-6d1f-4f0b-9a55-1d6f4f0a9b11")
PBI_TYPES = {"text": "string", "category": "string", "integer": "int64", "decimal": "double",
             "date": "dateTime", "boolean": "boolean"}
M_TYPES = {"text": "type text", "category": "type text", "integer": "Int64.Type", "decimal": "type number",
           "date": "type date", "boolean": "type logical"}


def tag(*parts: str) -> str:
    """A stable lineage tag, so regenerating a project does not change every ID."""
    return str(uuid.uuid5(_NS, "|".join(parts)))


def tmdl_name(name: str) -> str:
    """Quote a TMDL object name when it holds anything beyond letters, digits and underscore."""
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else "'" + name.replace("'", "''") + "'"


def m_string(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'


def m_ident(s: str) -> str:
    return s if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s) else f'#"{s.replace(chr(34), chr(34) * 2)}"'


def cell_text(df: pd.DataFrame, types: dict[str, str]) -> pd.DataFrame:
    """Every value as culture-neutral text; blanks as None. This is what Power Query parses back."""
    out = {}
    for c in df.columns:
        s, t = df[c], types[c]
        if t == "date":
            v = s.dt.strftime("%Y-%m-%d")
        elif t == "integer":
            v = s.map(lambda x: None if pd.isna(x) else str(int(x)))
        elif t == "decimal":
            v = s.map(lambda x: None if pd.isna(x) else repr(float(x)))
        elif t == "boolean":
            v = s.map(lambda x: None if pd.isna(x) else ("true" if x else "false"))
        else:
            v = s
        v = v.astype(object)
        out[c] = v.where(~s.isna(), None)
    return pd.DataFrame(out, columns=df.columns, dtype=object)


def embedded_payload(df: pd.DataFrame, types: dict[str, str]) -> str:
    """The same compressed JSON that Power BI's own 'Enter data' feature stores."""
    rows = [[None if v is None or v != v else v for v in r]
            for r in cell_text(df, types).itertuples(index=False, name=None)]
    raw = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    comp = zlib.compressobj(9, zlib.DEFLATED, -15)
    return base64.b64encode(comp.compress(raw) + comp.flush()).decode("ascii")


def _type_step(df: pd.DataFrame, types: dict[str, str], prev: str) -> str:
    pairs = ", ".join("{" + m_string(c) + ", " + M_TYPES[types[c]] + "}" for c in df.columns)
    return f'#"Changed Type" = Table.TransformColumnTypes({prev}, {{{pairs}}}, "en-US")'


def fact_query(df: pd.DataFrame, types: dict[str, str], payload: str | None) -> list[str]:
    if payload is not None:
        cols = ", ".join(f"{m_ident(c)} = _t" for c in df.columns)
        source = (f'Source = Table.FromRows(Json.Document(Binary.Decompress(Binary.FromText("{payload}", '
                  "BinaryEncoding.Base64), Compression.Deflate)), let _t = ((type nullable text) meta "
                  f"[Serialized.Text = true]) in type table [{cols}]),")
        return ["let", f"    {source}", f"    {_type_step(df, types, 'Source')}", "in", '    #"Changed Type"']
    names = ", ".join(m_string(c) for c in df.columns)
    return [
        "let",
        f'    Source = Csv.Document(File.Contents(DataFile), [Delimiter = ",", Columns = {df.shape[1]}, '
        "Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),",
        '    #"Promoted Headers" = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),',
        f'    #"Blanks as null" = Table.ReplaceValue(#"Promoted Headers", "", null, Replacer.ReplaceValue, {{{names}}}),',
        "    " + _type_step(df, types, '#"Blanks as null"'),
        "in", '    #"Changed Type"']


def _calendar_query(table: str, date_column: str) -> list[str]:
    src = f"{m_ident(table)}[{m_ident(date_column)}]"
    return [
        "let",
        f"    AllDates = List.RemoveNulls({src}),",
        "    FirstDate = #date(Date.Year(List.Min(AllDates)), 1, 1),",
        "    LastDate = #date(Date.Year(List.Max(AllDates)), 12, 31),",
        "    Dates = List.Dates(FirstDate, Duration.Days(LastDate - FirstDate) + 1, #duration(1, 0, 0, 0)),",
        '    Source = Table.FromList(Dates, Splitter.SplitByNothing(), type table [Date = date]),',
        '    AddYear = Table.AddColumn(Source, "Year", each Date.Year([Date]), Int64.Type),',
        '    AddQuarter = Table.AddColumn(AddYear, "Quarter", each "Q" & Text.From(Date.QuarterOfYear([Date])), type text),',
        '    AddMonthNo = Table.AddColumn(AddQuarter, "Month No", each Date.Month([Date]), Int64.Type),',
        '    AddMonth = Table.AddColumn(AddMonthNo, "Month", each Date.ToText([Date], "MMM", "en-US"), type text),',
        '    AddMonthStart = Table.AddColumn(AddMonth, "Month Start", each Date.StartOfMonth([Date]), type date),',
        '    AddQuarterStart = Table.AddColumn(AddMonthStart, "Quarter Start", each Date.StartOfQuarter([Date]), type date)',
        "in", "    AddQuarterStart"]


def _column(lines: list[str], table: str, name: str, dtype: str, *, fmt: str | None = None, hidden: bool = False,
            key: bool = False, sort_by: str | None = None, category: str | None = None, summarize: str = "none") -> None:
    lines.append(f"\tcolumn {tmdl_name(name)}")
    lines.append(f"\t\tdataType: {dtype}")
    if hidden:
        lines.append("\t\tisHidden")
    if key:
        lines.append("\t\tisKey")
    if fmt:
        lines.append(f"\t\tformatString: {fmt}")
    lines.append(f"\t\tlineageTag: {tag(table, 'column', name)}")
    if category:
        lines.append(f"\t\tdataCategory: {category}")
    lines.append(f"\t\tsummarizeBy: {summarize}")
    lines.append(f"\t\tsourceColumn: {name}")
    if sort_by:
        lines.append(f"\t\tsortByColumn: {tmdl_name(sort_by)}")
    lines += ["", "\t\tannotation SummarizationSetBy = User", ""]


def _partition(lines: list[str], table: str, query: list[str]) -> None:
    lines += [f"\tpartition {tmdl_name(table)} = m", "\t\tmode: import", "\t\tsource ="]
    lines += ["\t\t\t\t" + q for q in query]
    lines += ["", "\tannotation PBI_ResultType = Table", ""]


def build_model(spec: DashboardSpec, df: pd.DataFrame, types: dict[str, str], table: str,
                linked_csv: str | None = None) -> dict[str, str]:
    """Return {relative path: text} for the SemanticModel 'definition' folder."""
    payload = None if linked_csv else embedded_payload(df, types)
    files: dict[str, str] = {}
    lines = [f"table {tmdl_name(table)}", f"\tlineageTag: {tag(table)}", ""]

    for m in spec.measures:
        dax = generate_dax(m, spec, table, types).replace("\r\n", "\n").strip()
        note = " ".join(explain(m, spec, table).split())
        if note:
            lines.append(f"\t/// {note}")
        if "\n" in dax:
            lines.append(f"\tmeasure {tmdl_name(m.name)} =")
            lines += ["\t\t\t" + part if part.strip() else "" for part in dax.split("\n")]
        else:
            lines.append(f"\tmeasure {tmdl_name(m.name)} = {dax}")
        lines += [f"\t\tformatString: {format_string(m, spec.currency_symbol)}",
                  f"\t\tlineageTag: {tag(table, 'measure', m.name)}", ""]
    for c in df.columns:
        t = types[c]
        fmt = {"integer": "0", "date": "yyyy-mm-dd", "decimal": "#,0.00"}.get(t)
        _column(lines, table, c, PBI_TYPES[t], fmt=fmt)
    _partition(lines, table, fact_query(df, types, payload))
    files[f"tables/{table}.tmdl"] = "\n".join(lines) + "\n"

    has_calendar = bool(spec.date_column)
    if has_calendar:
        cal = [f"table {CALENDAR}", f"\tlineageTag: {tag(CALENDAR)}", "\tdataCategory: Time", ""]
        _column(cal, CALENDAR, "Date", "dateTime", fmt="yyyy-mm-dd", key=True)
        _column(cal, CALENDAR, "Year", "int64", fmt="0")
        _column(cal, CALENDAR, "Quarter", "string")
        _column(cal, CALENDAR, "Month No", "int64", fmt="0", hidden=True)
        _column(cal, CALENDAR, "Month", "string", sort_by="Month No")
        _column(cal, CALENDAR, "Month Start", "dateTime", fmt="mmm yyyy")
        _column(cal, CALENDAR, "Quarter Start", "dateTime", fmt="mmm yyyy")
        _partition(cal, CALENDAR, _calendar_query(table, spec.date_column))
        files[f"tables/{CALENDAR}.tmdl"] = "\n".join(cal) + "\n"
        files["relationships.tmdl"] = (
            f"relationship {tag(table, 'rel', spec.date_column)}\n"
            f"\tfromColumn: {tmdl_name(table)}.{tmdl_name(spec.date_column)}\n"
            f"\ttoColumn: {CALENDAR}.Date\n")
    if linked_csv:
        files["expressions.tmdl"] = (
            f"expression DataFile = {m_string(linked_csv)} meta [IsParameterQuery=true, Type=\"Text\", "
            f"IsParameterQueryRequired=true]\n\tlineageTag: {tag(table, 'DataFile')}\n\n"
            "\tannotation PBI_ResultType = Text\n")

    order = (["DataFile"] if linked_csv else []) + [table] + ([CALENDAR] if has_calendar else [])
    model = ["model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
             "\tsourceQueryCulture: en-US", "\tdataAccessOptions", "\t\tlegacyRedirects",
             "\t\treturnErrorValuesAsNull", "", "annotation __PBI_TimeIntelligenceEnabled = 0", "",
             f"annotation PBI_QueryOrder = {json.dumps(order, ensure_ascii=False)}", "",
             f"ref table {tmdl_name(table)}"]
    if has_calendar:
        model.append(f"ref table {CALENDAR}")
    files["model.tmdl"] = "\n".join(model) + "\n"
    files["database.tmdl"] = "database\n\tcompatibilityLevel: 1600\n"
    return files


def fits_embedded(df: pd.DataFrame, types: dict[str, str]) -> bool:
    return len(embedded_payload(df, types)) <= config.EMBED_LIMIT_CHARS


__all__ = ["build_model", "embedded_payload", "fits_embedded", "cell_text", "tag", "tmdl_name", "dax_literal"]
