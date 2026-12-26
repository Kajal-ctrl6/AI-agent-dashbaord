"""Turn messy cells into numbers and dates without guessing.

A value that cannot be read with certainty becomes blank and is counted, never invented.
"""
from __future__ import annotations

import datetime as dt
import re

import numpy as np
import pandas as pd

import config

_CURRENCY = re.compile(r"[$€£¥₹]|\b(?:rs\.?|inr|usd|eur|gbp)(?=\s|\d|$)", re.I)
_PLAIN = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
# 1,234,567 or Indian 12,34,567. "3,50" is ambiguous (decimal comma?) and is left alone.
_GROUPED = re.compile(r"[+-]?\d{1,3}(?:(?:,\d{3})+|(?:,\d{2})*,\d{3})(?:\.\d+)?")
_SYMBOLS = {"rs": "₹", "rs.": "₹", "inr": "₹", "usd": "$", "eur": "€", "gbp": "£"}
_NUMERIC_DATE = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?:[ T].*)?")
_ISO_DATE = re.compile(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[ T].*)?")
_TEXT_FORMATS = ("%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%d/%b/%Y", "%d-%b-%y",
                 "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y", "%b-%Y", "%b %Y", "%B %Y")


def is_missing(v: object) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip().lower() in config.MISSING_TOKENS
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def missing_mask(s: pd.Series) -> pd.Series:
    return s.map(is_missing).astype(bool)


def to_number(v: object) -> float:
    if isinstance(v, (bool, np.bool_)):
        return np.nan
    if isinstance(v, (int, float, np.number)):
        f = float(v)
        return f if np.isfinite(f) else np.nan
    if not isinstance(v, str):
        return np.nan
    t = v.strip()
    neg = t.startswith("(") and t.endswith(")")
    if neg:
        t = t[1:-1]
    t = _CURRENCY.sub("", t).strip()
    scale = 1.0
    if t.endswith("%"):
        t, scale = t[:-1].strip(), 0.01
    t = t.replace("\u00a0", "").replace(" ", "")
    if _PLAIN.fullmatch(t):
        n = float(t)
    elif _GROUPED.fullmatch(t):
        n = float(t.replace(",", ""))
    else:
        return np.nan
    n *= scale
    return -abs(n) if neg else n


def parse_numbers(s: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        return s.astype(float)
    return s.map(to_number).astype(float)


def detect_currency(s: pd.Series) -> str:
    """The currency symbol written in the cells, or '' when none is. Never assumed."""
    found: dict[str, int] = {}
    for v in s.dropna().head(500):
        if isinstance(v, str) and (m := _CURRENCY.search(v)) and re.search(r"\d", v):
            sym = _SYMBOLS.get(m.group(0).strip().lower(), m.group(0).strip())
            found[sym] = found.get(sym, 0) + 1
    return max(found, key=found.get) if found else ""


def _numeric_order(values: list[str]) -> str:
    """'dmy' or 'mdy' when the column proves it, otherwise 'unknown'."""
    first = second = False
    for v in values:
        m = _NUMERIC_DATE.fullmatch(v)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            first |= a > 12 >= b
            second |= b > 12 >= a
    if first and not second:
        return "dmy"
    if second and not first:
        return "mdy"
    return "unknown"


def _parse_one(v: object, order: str) -> pd.Timestamp | None:
    if isinstance(v, (dt.datetime, dt.date, pd.Timestamp, np.datetime64)):
        t = pd.Timestamp(v)
        return t.tz_localize(None) if t.tzinfo else t
    if not isinstance(v, str):
        return None
    t = v.strip()
    try:
        if _ISO_DATE.fullmatch(t):
            r = pd.Timestamp(t.replace("/", "-", 2).replace(".", "-", 2) if t[4] in "/." else t)
            return r.tz_localize(None) if r.tzinfo else r
        m = _NUMERIC_DATE.fullmatch(t)
        if m:
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y += (2000 if y < 70 else 1900) if y < 100 else 0
            d, mo = (a, b) if order == "dmy" else (b, a)
            tail = re.search(r"[ T](.+)$", t)
            base = pd.Timestamp(year=y, month=mo, day=d)
            return base + pd.Timedelta(_clock(tail.group(1))) if tail else base
    except (ValueError, OverflowError):
        return None
    for f in _TEXT_FORMATS:
        try:
            return pd.Timestamp(dt.datetime.strptime(t, f))
        except ValueError:
            continue
    return None


def _clock(t: str) -> str:
    p = dt.datetime.strptime(t.strip().upper(), "%I:%M %p") if t.strip().upper().endswith(("AM", "PM")) and t.count(":") == 1 \
        else dt.datetime.strptime(t.strip().upper(), "%I:%M:%S %p") if t.strip().upper().endswith(("AM", "PM")) \
        else dt.datetime.strptime(t.strip(), "%H:%M:%S" if t.count(":") == 2 else "%H:%M")
    return f"{p.hour}h {p.minute}m {p.second}s"


def parse_dates(s: pd.Series, order: str | None = None) -> tuple[pd.Series, str]:
    """Return (timestamps, order used). order is 'dmy', 'mdy' or 'assumed_dmy'."""
    if pd.api.types.is_datetime64_any_dtype(s):
        return (s.dt.tz_localize(None) if getattr(s.dt, "tz", None) else s).astype("datetime64[ns]"), "native"
    strings = [v.strip() for v in s if isinstance(v, str)]
    used = order or _numeric_order(strings)
    ambiguous = used == "unknown" and any(_NUMERIC_DATE.fullmatch(v) for v in strings)
    eff = "dmy" if used == "unknown" else used
    cache: dict[object, pd.Timestamp | None] = {}

    def parse(v: object):
        if is_missing(v):
            return pd.NaT
        key = v if isinstance(v, str) else None
        if key is not None and key in cache:
            return cache[key]
        r = _parse_one(v, eff)
        r = r if r is not None and 1900 <= r.year <= 2100 else pd.NaT
        if key is not None:
            cache[key] = r
        return r

    out = pd.to_datetime(pd.Series([parse(v) for v in s], index=s.index, dtype=object), errors="coerce")
    return out.astype("datetime64[ns]"), "assumed_dmy" if ambiguous else eff
