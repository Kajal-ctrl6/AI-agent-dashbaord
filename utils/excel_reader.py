"""Read .xlsx, .xls and .csv uploads into DataFrames, with errors a beginner can act on."""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pandas as pd

import config
from utils.value_parsing import is_missing


class FileReadError(Exception):
    """A problem with the file that the user can fix."""


def check_upload(name: str, data: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext not in config.SUPPORTED_EXTENSIONS:
        raise FileReadError(f"'{name}' is not supported. Please upload .xlsx, .xls or .csv.")
    if not data:
        raise FileReadError(f"'{name}' is empty.")
    if len(data) > config.MAX_FILE_SIZE_MB * 1_048_576:
        raise FileReadError(f"'{name}' is larger than the {config.MAX_FILE_SIZE_MB} MB limit.")
    return ext


def list_sheets(name: str, data: bytes) -> list[str]:
    """Sheet names, or an empty list for a CSV file."""
    ext = check_upload(name, data)
    return [] if ext == ".csv" else [str(s) for s in _open(data, ext).sheet_names]


def _open(data: bytes, ext: str) -> pd.ExcelFile:
    try:
        return pd.ExcelFile(io.BytesIO(data), engine="xlrd" if ext == ".xls" else "openpyxl")
    except Exception as exc:  # each engine raises its own error classes
        raise FileReadError("This Excel file is damaged, password-protected or not a real workbook. "
                            "Open it in Excel, save it again as .xlsx and retry.") from exc


def read_table(name: str, data: bytes, sheet: str | None = None) -> pd.DataFrame:
    ext = check_upload(name, data)
    df = _read_csv(data) if ext == ".csv" else _read_sheet(data, ext, sheet)
    blank = df.map(is_missing) if len(df) else df
    if len(df):
        unnamed_empty = [bool(blank.iloc[:, i].all()) and str(c).startswith("Unnamed:") for i, c in enumerate(df.columns)]
        df = df.loc[~blank.all(axis=1), [not u for u in unnamed_empty]].reset_index(drop=True)
    if df.empty or not df.shape[1]:
        raise FileReadError(f"No data rows were found in {f'sheet {sheet!r}' if sheet else repr(name)}.")
    df.columns = [str(c) for c in df.columns]
    return df


def _read_csv(data: bytes) -> pd.DataFrame:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        sep = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|").delimiter
    except csv.Error:
        sep = ","
    try:
        return pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError as exc:
        raise FileReadError("The CSV file has no data.") from exc
    except pd.errors.ParserError as exc:
        raise FileReadError(f"The CSV file could not be read: {exc}") from exc


def _read_sheet(data: bytes, ext: str, sheet: str | None) -> pd.DataFrame:
    book = _open(data, ext)
    sheet = sheet or book.sheet_names[0]
    if sheet not in book.sheet_names:
        raise FileReadError(f"The workbook has no sheet called '{sheet}'.")
    return pd.read_excel(book, sheet_name=sheet, dtype=object)


def combine_sheets(tables: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, str]:
    """Join several sheets into one table and say in words how it was done.

    Sheets with the same columns are stacked. A sheet that shares exactly one column with the
    first sheet, and has one row per value of it, is looked up. Anything else is refused: a
    guessed join would silently change totals.
    """
    items = list(tables.items())
    base_name, base = items[0]
    if len(items) == 1:
        return base, f"Sheet '{base_name}'."
    if all(set(t.columns) == set(base.columns) for _, t in items):
        out = pd.concat([t[base.columns].assign(**{"Source Sheet": n}) for n, t in items], ignore_index=True)
        return out, f"{len(items)} sheets with the same columns were stacked ({len(out):,} rows). 'Source Sheet' says where each row came from."
    out, notes = base, []
    for name, t in items[1:]:
        shared = [c for c in t.columns if c in out.columns]
        if len(shared) != 1:
            raise FileReadError(f"Sheets '{base_name}' and '{name}' cannot be combined safely: they share "
                                f"{len(shared) or 'no'} columns. They need the same columns, or exactly one shared ID column.")
        key = shared[0]
        k = t[key].map(lambda v: str(v).strip())
        if k.duplicated().any():
            raise FileReadError(f"'{name}' has more than one row per {key}, so joining it would repeat rows of "
                                f"'{base_name}' and inflate totals. Select the detailed sheet first, or use one sheet.")
        right = t.drop(columns=[key]).assign(__k=k)
        out = out.assign(__k=out[key].map(lambda v: str(v).strip())).merge(right, on="__k", how="left").drop(columns="__k")
        notes.append(f"'{name}' was looked up by {key}")
    return out, f"Starting from '{base_name}': " + "; ".join(notes) + "."
