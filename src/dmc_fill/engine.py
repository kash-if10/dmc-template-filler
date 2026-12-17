"""Match construction sheets to DMC templates and build the filled XML in memory.

Nothing is written to disk here; the CLI and the desktop app decide where output goes.
"""

from dataclasses import dataclass, field
from pathlib import Path

from . import source, template
from .convert import Issue, Rules, convert, date_order
from .matcher import Match, best_matches, distinctive_fields, match_with, source_id
from .template import CellValue, Sheet

SKIP = "__skip__"  # mapping choice: leave the sheet as delivered
CLEAR = "__clear__"  # mapping choice: remove the sheet's existing data rows


@dataclass
class Options:
    fixes: frozenset = frozenset()  # 'sheet|kind:FIELD' keys the user allowed to fix, or '*'
    mapping: dict = field(default_factory=dict)  # sheet name -> SKIP, CLEAR or a source_id()
    defaults: dict = field(default_factory=dict)  # field name -> value for empty mandatory cells

    def rules_for(self, sheet: str, order: str | None) -> Rules:
        keys = {k.split("|", 1)[1] for k in self.fixes if k.startswith(sheet + "|")}
        return Rules(frozenset(keys | ({"*"} & set(self.fixes))), order)


@dataclass
class SheetResult:
    sheet: Sheet
    match: Match | None
    rows: list[dict[int, CellValue]] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    blanks: dict[str, int] = field(default_factory=dict)  # mandatory field -> rows left empty
    defaulted: dict[str, tuple[str, int]] = field(default_factory=dict)  # field -> (value, rows)
    cleared: bool = False

    @property
    def write(self) -> bool:
        return bool(self.match) or self.cleared


@dataclass
class TemplateResult:
    path: Path
    text: str
    sheets: list[SheetResult]

    @property
    def filled(self) -> list[SheetResult]:
        return [s for s in self.sheets if s.write]

    def render(self) -> str:
        return template.render(self.text, [s.sheet for s in self.sheets],
                               {s.sheet.name: s.rows for s in self.filled})


def load_sources(paths: list[Path]) -> tuple[list[source.SourceTable], list[tuple[Path, str]]]:
    """Read every construction sheet. Returns (tables, [(path, error)]) - a bad file never stops the rest."""
    tables, errors = [], []
    for p in paths:
        try:
            tables += source.load(p)
        except Exception as exc:
            errors.append((p, f"{type(exc).__name__}: {exc}"))
    return tables, errors


def is_template(path: Path) -> bool:
    try:
        return bool(template.parse(template.decode(path.read_bytes())))
    except Exception:
        return False


def _value(src_row, col):
    return src_row[col - 1] if col - 1 < len(src_row) else None


def _fill(res: SheetResult, opts: Options):
    match, sheet = res.match, res.sheet
    date_cols = [c for c, f in match.columns.items() if f.kind == "EDA"]
    order = date_order(_value(r, c) for r in match.source.rows for c in date_cols)
    rules = opts.rules_for(sheet.name, order)
    for n, src_row in enumerate(match.source.rows, start=1):
        row = {}
        for col, fld in match.columns.items():
            cell, issue = convert(_value(src_row, col), fld, rules)
            if issue:
                issue.row = n
                res.issues.append(issue)
            if cell:
                row[fld.col] = cell
        if row:
            res.rows.append(row)
    # Mandatory fields left empty: fill from the user's defaults, or report them.
    for f in sheet.fields:
        if not f.mandatory:
            continue
        empty = [r for r in res.rows if f.col not in r]
        if not empty:
            continue
        value = str(opts.defaults.get(f.name, "")).strip()
        cell = convert(value, f, Rules(frozenset({"*"})))[0] if value else None
        if cell:
            for r in empty:
                r[f.col] = cell
            res.defaulted[f.name] = (value, len(empty))
        else:
            res.blanks[f.name] = len(empty)


def fill_template(path: Path, tables: list[source.SourceTable], opts: Options = Options()) -> TemplateResult:
    text = template.decode(path.read_bytes())
    sheets = template.parse(text)
    distinctive = distinctive_fields(sheets)
    by_id = {source_id(t): t for t in tables}
    results = []
    for sheet in sheets:
        choice = opts.mapping.get(sheet.name)
        if choice == CLEAR:
            results.append(SheetResult(sheet, None, cleared=True))
            continue
        if choice == SKIP:
            match = None
        elif choice in by_id:
            match = match_with(sheet, by_id[choice])
        else:
            match = best_matches(sheet, tables, distinctive[sheet.name])
        res = SheetResult(sheet, match)
        if match:
            _fill(res, opts)
        results.append(res)
    return TemplateResult(path, text, results)


FIXABLE = ("date_format", "number_format")


def describe(issue: Issue) -> str:
    f, v = issue.field.name, issue.value
    if issue.kind in FIXABLE and issue.applied:
        return f"{f}: '{v}' converted to '{issue.fix}'"
    return {
        "date_format": f"{f}: '{v}' is a date in a format DMC does not accept (can be converted to '{issue.fix}')",
        "number_format": f"{f}: '{v}' is a number with separators (can be converted to '{issue.fix}')",
        "not_date": f"{f}: '{v}' is not a date, written as text",
        "not_time": f"{f}: '{v}' is not a time, written as text",
        "not_numeric": f"{f}: '{v}' is not numeric, written as text",
        "rounded": f"{f}: {v} rounded to {issue.field.decimals} decimals",
        "too_long": f"{f}: '{v}' is longer than the template length {issue.field.length} (written in full, SAP truncates it)",
    }[issue.kind]
