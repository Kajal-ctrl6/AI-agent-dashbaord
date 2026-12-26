"""Check DAX and generated project files before the user gets them.

DAX: a small tokenizer checks functions, tables, columns, measures, brackets and circular
references. It proves references are real; only Power BI itself can prove a formula is
semantically right.
Files: every JSON file is validated against Microsoft's published schema (bundled in
powerbi/schemas), and every field a visual uses must exist in the model.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft7Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

from dashboard.specification import DashboardSpec
from powerbi.dax_generator import CALENDAR, generate_dax

SCHEMA_DIR = Path(__file__).parent / "schemas"
_URL = "https://developer.microsoft.com/json-schemas/"

FUNCTIONS = set("""
ABS ADDCOLUMNS ALL ALLEXCEPT ALLNOBLANKROW ALLSELECTED AND AVERAGE AVERAGEA AVERAGEX BLANK CALCULATE CALCULATETABLE
CALENDAR CALENDARAUTO CEILING COALESCE COMBINEVALUES CONCATENATE CONCATENATEX CONTAINS CONTAINSSTRING CONVERT COUNT COUNTA
COUNTAX COUNTBLANK COUNTROWS COUNTX CROSSFILTER CROSSJOIN CURRENCY DATE DATEADD DATEDIFF DATESBETWEEN DATESINPERIOD
DATESMTD DATESQTD DATESYTD DATEVALUE DAY DISTINCT DISTINCTCOUNT DISTINCTCOUNTNOBLANK DIVIDE EARLIER EDATE ENDOFMONTH
ENDOFQUARTER ENDOFYEAR EOMONTH ERROR EVEN EXACT EXCEPT EXP FILTER FILTERS FIND FIRSTDATE FIRSTNONBLANK FIRSTNONBLANKVALUE
FIXED FLOOR FORMAT GENERATE GENERATEALL GENERATESERIES GEOMEAN GEOMEANX GROUPBY HASONEFILTER HASONEVALUE HOUR IF IFERROR INT
INTERSECT ISBLANK ISCROSSFILTERED ISEMPTY ISERROR ISEVEN ISFILTERED ISINSCOPE ISLOGICAL ISNONTEXT ISNUMBER ISODD ISTEXT
KEEPFILTERS LASTDATE LASTNONBLANK LASTNONBLANKVALUE LEFT LEN LN LOG LOG10 LOOKUPVALUE LOWER MAX MAXA MAXX MEDIAN MEDIANX MID MIN
MINA MINUTE MINX MOD MONTH MROUND NATURALINNERJOIN NATURALLEFTOUTERJOIN NEXTDAY NEXTMONTH NEXTQUARTER NEXTYEAR NOT NOW ODD
OPENINGBALANCEMONTH OPENINGBALANCEQUARTER OPENINGBALANCEYEAR CLOSINGBALANCEMONTH CLOSINGBALANCEQUARTER CLOSINGBALANCEYEAR
OR PARALLELPERIOD PERCENTILE.EXC PERCENTILE.INC PERCENTILEX.EXC PERCENTILEX.INC POWER PREVIOUSDAY PREVIOUSMONTH
PREVIOUSQUARTER PREVIOUSYEAR PRODUCT PRODUCTX QUARTER QUOTIENT RANK.EQ RANKX RELATED RELATEDTABLE REMOVEFILTERS REPLACE REPT RIGHT
ROUND ROUNDDOWN ROUNDUP ROW SAMEPERIODLASTYEAR SEARCH SECOND SELECTCOLUMNS SELECTEDVALUE SIGN SQRT STARTOFMONTH
STARTOFQUARTER STARTOFYEAR STDEV.P STDEV.S STDEVX.P STDEVX.S SUBSTITUTE SUM SUMMARIZE SUMMARIZECOLUMNS SUMX SWITCH TIME
TIMEVALUE TODAY TOPN TOTALMTD TOTALQTD TOTALYTD TREATAS TRIM TRUE FALSE TRUNC UNICHAR UNION UPPER USERELATIONSHIP VALUE VALUES
VAR.P VAR.S VARX.P VARX.S WEEKDAY WEEKNUM YEAR YEARFRAC
""".split())
_KEYWORDS = {"VAR", "RETURN", "IN", "NOT", "ASC", "DESC", "DENSE", "SKIP", "BOTH", "NONE", "ONEWAY", "DAY", "MONTH",
             "QUARTER", "YEAR", "TRUE", "FALSE", "INTEGER", "DOUBLE", "STRING", "BOOLEAN", "DATETIME", "CURRENCY",
             "SECOND", "MINUTE", "HOUR", "WEEK", "BLANKS", "FIRST", "LAST", "DEFAULT"}
_NUMERIC_ONLY = {"SUM", "AVERAGE", "MEDIAN", "GEOMEAN", "PRODUCT", "STDEV.P", "STDEV.S", "VAR.P", "VAR.S",
                 "PERCENTILE.INC", "PERCENTILE.EXC"}
CALENDAR_COLUMNS = {"date": "date", "year": "integer", "quarter": "text", "month no": "integer", "month": "text",
                    "month start": "date", "quarter start": "date"}
_TOKEN = re.compile(r"""
    (?P<comment>//[^\n]*|--[^\n]*|/\*.*?\*/)|(?P<string>"(?:[^"]|"")*")|(?P<table>'(?:[^']|'')+')
  |(?P<ref>\[(?:[^\]]|\]\])+\])|(?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|(?P<name>[^\W\d][\w]*(?:\.[A-Za-z]+)?)
  |(?P<op>&&|\|\||<>|<=|>=|==|[-+*/^&=<>(),{}.;:])|(?P<ws>\s+)|(?P<bad>.)""", re.X | re.S)


def tokenize(dax: str) -> list[tuple[str, str]]:
    return [(m.lastgroup or "", m.group(0)) for m in _TOKEN.finditer(dax) if m.lastgroup not in ("ws", "comment")]


def validate_dax(dax: str, table: str, types: dict[str, str], measures: list[str], has_calendar: bool,
                 own_name: str | None = None) -> list[str]:
    """Problems found in a DAX expression, as plain sentences. Empty list = passed."""
    problems: list[str] = []
    if not dax.strip():
        return ["The formula is empty."]
    if len(dax) > 10_000:
        return ["The formula is too long."]
    cols = {c.lower(): t for c, t in types.items()}
    tables = {table.lower(): cols}
    if has_calendar:
        tables[CALENDAR.lower()] = CALENDAR_COLUMNS
    known_measures = {m.lower() for m in measures}
    toks = tokenize(dax)
    if not toks:
        return ["The formula is empty."]
    variables = {toks[i + 1][1].lower() for i, (_, v) in enumerate(toks[:-1]) if v.upper() == "VAR"}
    for v in sorted(variables):
        # LASTDATE is a function, so "VAR LastDate" is a syntax error in Power BI.
        if v.upper() in FUNCTIONS or v.upper() in _KEYWORDS or v in tables:
            problems.append(f"Rename the variable '{v}': DAX already uses that name.")
    made_columns = {v[1:-1].lower() for k, v in toks if k == "string"}  # names given in ADDCOLUMNS etc.
    stack: list[str] = []
    pairs = {")": "(", "}": "{"}
    if len(toks) > 1 and toks[1][1] in ("=", ":") and toks[0][0] in ("name", "ref"):
        problems.append("Write only the formula, without 'Name =' in front.")
    for i, (kind, val) in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ("", "")
        prev = toks[i - 1] if i else ("", "")
        if kind == "bad":
            problems.append(f"Unexpected character {val!r}.")
        elif kind == "op" and val in "({":
            stack.append(val)
        elif kind == "op" and val in ")}":
            if not stack or stack.pop() != pairs[val]:
                problems.append("The brackets do not match.")
                break
        elif kind in ("table", "name"):
            name = val[1:-1].replace("''", "'") if kind == "table" else val
            if kind == "name" and nxt[1] == "(":
                if val.upper() not in FUNCTIONS and val.upper() not in ("NOT", "IN", "RETURN"):
                    problems.append(f"'{val}' is not a supported DAX function.")
                elif val.upper() in _NUMERIC_ONLY:
                    problems += _numeric_arg(toks, i, tables, val.upper())
                continue
            if name.lower() in tables:
                if nxt[0] == "ref":
                    c = nxt[1][1:-1].replace("]]", "]")
                    if c.lower() not in tables[name.lower()] and not (name.lower() == table.lower() and c.lower() in known_measures):
                        problems.append(f"Column '{c}' does not exist in table '{name}'.")
            elif kind == "table" or nxt[0] == "ref":
                problems.append(f"Table '{name}' does not exist. Use '{table}'" + (" or 'Calendar'." if has_calendar else "."))
            elif name.lower() not in variables and name.upper() not in _KEYWORDS:
                problems.append(f"'{name}' is not a table, variable or keyword.")
        elif kind == "ref" and prev[0] not in ("table", "name"):
            _check_bare(val, known_measures, made_columns, cols, own_name, table, problems)
        elif kind == "ref" and prev[0] == "name" and prev[1].upper() in ("RETURN", "IN", "NOT"):
            _check_bare(val, known_measures, made_columns, cols, own_name, table, problems)
    if stack:
        problems.append("A bracket is opened but never closed.")
    if toks[-1][0] == "op" and toks[-1][1] not in ")}":
        problems.append(f"The formula ends with '{toks[-1][1]}'.")
    return list(dict.fromkeys(problems))


def _check_bare(val: str, measures: set[str], made: set[str], cols: dict, own: str | None, table: str, out: list[str]) -> None:
    n = val[1:-1].replace("]]", "]").lower()
    if own and n == own.lower():
        out.append("A measure cannot refer to itself.")
    elif n not in measures and n not in made:
        if n in cols:
            out.append(f"Write the column with its table: '{table}'{val}.")
        else:
            out.append(f"Measure {val} does not exist.")


def _numeric_arg(toks: list, i: int, tables: dict, fn: str) -> list[str]:
    if i + 3 < len(toks) and toks[i + 2][0] in ("table", "name") and toks[i + 3][0] == "ref":
        t = toks[i + 2][1].strip("'").replace("''", "'").lower()
        c = toks[i + 3][1][1:-1]
        dtype = tables.get(t, {}).get(c.lower())
        if dtype and dtype not in ("integer", "decimal"):
            return [f"{fn} needs a number column, but '{c}' is {dtype}."]
    return []


def measure_dependencies(dax: str, measures: list[str]) -> set[str]:
    known = {m.lower() for m in measures}
    return {v[1:-1].replace("]]", "]").lower() for k, v in tokenize(dax) if k == "ref"} & known


def validate_measures(spec: DashboardSpec, table: str, types: dict[str, str]) -> dict[str, list[str]]:
    """{measure name: problems} for every measure that is not valid."""
    names = [m.name for m in spec.measures]
    out: dict[str, list[str]] = {}
    deps: dict[str, set[str]] = {}
    seen: set[str] = set()
    cols = {c.lower() for c in types}
    for m in spec.measures:
        problems = []
        key = m.name.lower()
        if key in seen:
            problems.append("Two measures have this name.")
        if key in cols:
            problems.append("A measure cannot have the same name as a column.")
        seen.add(key)
        try:
            dax = generate_dax(m, spec, table, types)
            problems += validate_dax(dax, table, types, names, bool(spec.date_column), m.name)
            deps[key] = measure_dependencies(dax, names)
        except ValueError as exc:
            problems.append(str(exc))
        if problems:
            out[m.name] = problems
    for m in spec.measures:
        stack, visited = list(deps.get(m.name.lower(), ())), set()
        while stack:
            d = stack.pop()
            if d == m.name.lower():
                out.setdefault(m.name, []).append("It depends on itself through other measures.")
                break
            if d not in visited:
                visited.add(d)
                stack += deps.get(d, ())
    return out


# ---- project files ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _registry() -> Registry:
    resources = []
    for p in (SCHEMA_DIR / "fabric").rglob("*.json"):
        # Files refer to each other by path, so register them by path and not by $id.
        doc = json.loads(p.read_text("utf-8"))
        doc.pop("$id", None)
        resources.append((_URL + p.relative_to(SCHEMA_DIR).as_posix(), Resource.from_contents(doc, default_specification=DRAFT7)))
    return Registry().with_resources(resources)


@lru_cache(maxsize=32)
def _schema_validator(url: str) -> Draft7Validator | None:
    path = SCHEMA_DIR / url.removeprefix(_URL)
    if not url.startswith(_URL) or not path.is_file():
        return None
    return Draft7Validator({"$ref": url}, registry=_registry())


@lru_cache(maxsize=1)
def _theme_validator() -> Draft7Validator:
    return Draft7Validator(json.loads((SCHEMA_DIR / "reportThemeSchema-2.160.json").read_text("utf-8")))


def _errors(v: Draft7Validator, doc: dict, name: str) -> list[str]:
    out = []
    for e in sorted(v.iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))[:5]:
        out.append(f"{name}: {'/'.join(map(str, e.absolute_path)) or '(top)'}: {e.message[:200]}")
    return out


def _fields(node: object, aliases: dict[str, str], found: list[tuple[str, str, str]]) -> None:
    if isinstance(node, dict):
        if isinstance(node.get("From"), list):
            aliases = {**aliases, **{f["Name"]: f["Entity"] for f in node["From"] if "Entity" in f}}
        for kind in ("Column", "Measure"):
            f = node.get(kind)
            if isinstance(f, dict) and "Property" in f:
                ref = f["Expression"]["SourceRef"]
                found.append((kind, ref.get("Entity") or aliases.get(ref.get("Source"), "?"), f["Property"]))
        for v in node.values():
            _fields(v, aliases, found)
    elif isinstance(node, list):
        for v in node:
            _fields(v, aliases, found)


def validate_project(root: Path, spec: DashboardSpec, table: str, types: dict[str, str]) -> dict:
    """Validate a written project folder. Returns {'ok', 'errors', 'checks'}."""
    errors: list[str] = []
    checks: list[str] = []
    root = Path(root)
    docs: dict[str, dict] = {}
    n_schema = 0
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if p.suffix in (".json", ".pbip", ".pbir", ".pbism") or p.name == ".platform":
            raw = p.read_bytes()
            if raw.startswith(b"\xef\xbb\xbf"):
                errors.append(f"{rel}: must be saved without a byte order mark.")
            try:
                doc = json.loads(raw.decode("utf-8"))
            except ValueError as exc:
                errors.append(f"{rel}: not valid JSON ({exc}).")
                continue
            docs[rel] = doc
            if "RegisteredResources" in rel:
                errors += _errors(_theme_validator(), doc, rel)
                n_schema += 1
            elif "$schema" in doc:
                v = _schema_validator(doc["$schema"])
                if v is None:
                    errors.append(f"{rel}: unknown schema {doc['$schema']}.")
                else:
                    errors += _errors(v, doc, rel)
                    n_schema += 1
    checks.append(f"{n_schema} files match Microsoft's published schemas")

    for need in ("definition.pbir", "definition/version.json", "definition/report.json", "definition/pages/pages.json"):
        if not any(k.endswith(".Report/" + need) for k in docs):
            errors.append(f"The report file {need} is missing.")
    for need in ("definition/model.tmdl", "definition/database.tmdl"):
        if not list(root.glob("*.SemanticModel/" + need)):
            errors.append(f"The model file {need} is missing.")

    allowed_cols = {table: set(types)}
    if spec.date_column:
        allowed_cols[CALENDAR] = {"Date", "Year", "Quarter", "Month No", "Month", "Month Start", "Quarter Start"}
    measure_names = {m.name for m in spec.measures}
    n_fields = n_visuals = 0
    for rel, doc in docs.items():
        if not rel.endswith(("visual.json", "page.json")):
            continue
        n_visuals += rel.endswith("visual.json")
        found: list[tuple[str, str, str]] = []
        _fields(doc, {}, found)
        for kind, entity, prop in found:
            n_fields += 1
            ok = prop in measure_names and entity == table if kind == "Measure" else prop in allowed_cols.get(entity, ())
            if not ok:
                errors.append(f"{rel}: uses {kind.lower()} {entity}[{prop}], which is not in the model.")
    expected = 1 + len(spec.slicers) + len(spec.kpis) + len(spec.charts)
    if n_visuals != expected:
        errors.append(f"Expected {expected} visuals but found {n_visuals}.")
    checks.append(f"{n_visuals} visuals written, as planned")
    checks.append(f"{n_fields} field references exist in the model")

    bad = validate_measures(spec, table, types)
    errors += [f"Measure '{n}': {' '.join(p)}" for n, p in bad.items()]
    checks.append(f"{len(spec.measures)} DAX measures use real columns and supported functions")
    return {"ok": not errors, "errors": errors, "checks": checks if not errors else []}
