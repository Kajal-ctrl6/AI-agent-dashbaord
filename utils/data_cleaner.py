"""Prepare the table Power BI will load. Works on a copy; the upload is never changed."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from agents.data_profiler import DatasetProfile, profile_table, safe_column_names, safe_table_name
from utils.value_parsing import detect_currency, missing_mask, parse_dates, parse_numbers


@dataclass
class PreparedData:
    df: pd.DataFrame
    types: dict[str, str]
    profile: DatasetProfile
    log: list[str] = field(default_factory=list)


def prepare(raw: pd.DataFrame, columns: pd.DataFrame, dataset_name: str, *, table_name: str | None = None,
            remove_duplicates: bool = False, date_order: str | None = None) -> PreparedData:
    """Apply the user's column names and types. Every change is written to the log."""
    keep = [i for i, k in enumerate(columns["keep"]) if bool(k)]
    if not keep:
        raise ValueError("Keep at least one column.")
    names = safe_column_names([str(columns["name"].iloc[i]) for i in keep])
    out: dict[str, pd.Series] = {}
    types: dict[str, str] = {}
    originals, unparsed, currencies, log = {}, {}, {}, []

    for i, name in zip(keep, names):
        s, want = raw.iloc[:, i], str(columns["type"].iloc[i])
        originals[name] = str(raw.columns[i])
        if name != str(raw.columns[i]):
            log.append(f"Column '{raw.columns[i]}' is called '{name}' in the report.")
        miss = missing_mask(s)
        if want in ("integer", "decimal"):
            v = parse_numbers(s.where(~miss))
            currencies[name] = detect_currency(s)
            if want == "integer":
                if (v.dropna() % 1 != 0).any():
                    want = "decimal"
                    log.append(f"'{name}' has decimals, so it is stored as Decimal and not Integer.")
                else:
                    v = v.astype("Int64")
            if isinstance(s.dropna().iloc[0] if s.notna().any() else None, str):
                log.append(f"'{name}': text was converted to numbers.")
        elif want == "date":
            v, order = parse_dates(s, date_order)
            if order == "assumed_dmy":
                log.append(f"'{name}': dates such as 05/04/2024 could be read two ways; day/month/year was assumed. "
                           "You can change this under 'Date order'.")
            if (v.dropna() != v.dropna().dt.normalize()).any():
                hour = safe_column_names(names + [f"{name} Hour"])[-1]
                out[hour] = v.dt.hour.astype("Int64")
                types[hour], originals[hour] = "integer", f"{raw.columns[i]} (hour)"
                v = v.dt.normalize()
                log.append(f"'{name}' also held a time of day. The date is kept and the hour is in '{hour}'.")
        elif want == "boolean":
            t = s.astype(str).str.strip().str.lower()
            v = t.map({"true": True, "false": False, "yes": True, "no": False, "y": True, "n": False,
                       "1": True, "0": False, "1.0": True, "0.0": False}).astype("boolean")
        else:
            v = s.map(lambda x: _text(x)).where(~miss, None).astype(object)
            trimmed = int(sum(isinstance(a, str) and a != b for a, b in zip(s[~miss], v[~miss])))
            if trimmed:
                log.append(f"'{name}': spaces around {trimmed} values were removed.")
        bad = int((v.isna() & ~miss).sum())
        if bad:
            unparsed[name] = bad
            log.append(f"'{name}': {bad} values are not a valid {want} and are blank in the prepared data.")
        out[name], types[name] = v, want

    df = pd.DataFrame(out).reset_index(drop=True)
    if remove_duplicates:
        before = len(df)
        df = df.drop_duplicates().reset_index(drop=True)
        log.append(f"{before - len(df)} exact duplicate rows were removed.")
    table = safe_table_name(table_name or dataset_name)
    prof = profile_table(df, types, dataset_name, table, originals, unparsed, currencies, log)
    return PreparedData(df=df, types=types, profile=prof, log=log)


def _text(x: object) -> object:
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return str(x).strip() if not isinstance(x, pd.Timestamp) else f"{x:%Y-%m-%d}"
