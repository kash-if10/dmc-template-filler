"""Match construction-sheet tables to template sheets and their columns to template fields.

A template sheet is matched to a source table by, in order of weight:
  1. the SAP structure (table) name, e.g. S_WORK_CNTR_HDR;
  2. the sheet name ('Work Center Header' == 'Work Center Header');
  3. how many of the source columns land on a template field (coverage).
Columns are matched by SAP field name first, then by field description. A description is only
used for source columns that have no field name, so an unrelated column that happens to share a
SAP field name with another structure is never pulled in by its label.

Sub-sheets of one DMC object repeat the parent's key fields (INFNR, EKORG, ... on every PIR sheet),
so a source table must also fill at least one field that is *distinctive* to the template sheet -
not present on any other sheet of the template. Otherwise the Conditions tab of a construction sheet
would also fill the Scales sheet through the shared keys alone.
"""

import re
from dataclasses import dataclass, field

from .source import Column, SourceTable
from .template import Field, Sheet

MIN_COVERAGE = 0.6  # share of a source table's filled columns that must land on a field
MIN_MATCHED = 3  # ... and at least this many of them


@dataclass
class Match:
    sheet: Sheet
    source: SourceTable
    columns: dict[int, Field]  # source column (1-based) -> template field
    via: dict[int, str]  # source column -> 'name' or 'description'
    unmapped: list[Column]
    coverage: float
    table_equal: bool
    notes: list[str] = field(default_factory=list)
    also_matches: list[str] = field(default_factory=list)  # other sources that scored as well
    manual: bool = False  # chosen by the user rather than by score


def source_id(t: SourceTable) -> str:
    return f"{t.file}|{t.sheet}"


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


def _field_for(code: str, by_name: dict[str, Field]) -> Field | None:
    """The template field a source field name refers to; 'S4 INFNR' or 'INFNR (legacy)' -> INFNR."""
    f = by_name.get(code.upper())
    if f:
        return f
    hits = {t for t in re.split(r"[^A-Z0-9_/]+", code.upper()) if t in by_name}
    return by_name[hits.pop()] if len(hits) == 1 else None


def _map_columns(sheet: Sheet, source: SourceTable):
    by_name = {f.name.upper(): f for f in sheet.fields}
    by_desc = {}
    for f in sheet.fields:
        by_desc.setdefault(_norm(f.description), []).append(f)
    cols = {}
    via = {}
    taken = set()
    notes = []
    candidates = [c for c in source.columns if source.has_values(c.col)]
    for c in candidates:
        f = _field_for(c.code, by_name) if c.code else None
        if f and f.name in taken:
            notes.append(f"column {c.code} (source col {c.col}) duplicates an earlier column, ignored")
            continue
        if not f:
            continue
        cols[c.col], via[c.col] = f, "name"
        taken.add(f.name)
        if f.name.upper() != c.code.upper():
            notes.append(f"source column '{c.code}' used for field {f.name}")
    # Descriptions only for columns without a field name, and only when unambiguous.
    for c in candidates:
        if c.col in cols or c.code:
            continue
        options = by_desc.get(_norm(c.description), []) if c.description else []
        if len(options) == 1 and options[0].name not in taken:
            cols[c.col], via[c.col] = options[0], "description"
            taken.add(options[0].name)
    unmapped = [c for c in candidates if c.col not in cols]
    return cols, via, unmapped, notes, len(candidates)


def _years(text: str) -> set[str]:
    return set(re.findall(r"20\d\d", text))


def _name_score(a: str, b: str) -> int:
    """2 = same sheet name, 1 = one name contains the other ('Condition' / 'Conditions'), else 0."""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0
    if a == b:
        return 2
    return 1 if a in b or b in a else 0


def match_with(sheet: Sheet, src: SourceTable) -> Match:
    """Match a sheet to the source table the user picked, whatever its score."""
    cols, via, unmapped, notes, n = _map_columns(sheet, src)
    table_equal = bool(src.table) and src.table == sheet.table
    return Match(sheet, src, cols, via, unmapped, len(cols) / n if n else 0, table_equal, notes,
                 manual=True)


def distinctive_fields(sheets: list[Sheet]) -> dict[str, set[str]]:
    """Per sheet name, the field names no other sheet of the template has."""
    out = {}
    for s in sheets:
        others = {f.name for o in sheets if o is not s for f in o.fields}
        out[s.name] = {f.name for f in s.fields} - others
    return out


def best_matches(sheet: Sheet, sources: list[SourceTable], distinctive: set[str] | None = None) -> Match | None:
    scored = []
    for src in sources:
        cols, via, unmapped, notes, n = _map_columns(sheet, src)
        if not cols:
            continue
        coverage = len(cols) / n if n else 0
        table_equal = bool(src.table) and src.table == sheet.table
        if not table_equal and not (len(cols) >= MIN_MATCHED and coverage >= MIN_COVERAGE):
            continue
        if not table_equal and distinctive and not distinctive & {f.name for f in cols.values()}:
            continue
        # A tab named for another year than its file (e.g. 'Prices 2023' in a 2024 workbook) is stale.
        stale = bool(_years(src.sheet) - _years(src.file.name))
        scored.append(((table_equal, _name_score(src.sheet, sheet.name), not stale, round(coverage, 6), len(cols)),
                       Match(sheet, src, cols, via, unmapped, coverage, table_equal, notes)))
    if not scored:
        return None
    scored.sort(key=lambda s: s[0], reverse=True)
    top_key, top = scored[0]
    top.also_matches = [f"{m.source.file.name} [{m.source.sheet}]" for k, m in scored[1:]
                        if k[:2] == top_key[:2]]
    return top
