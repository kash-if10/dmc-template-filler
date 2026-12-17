"""Convert construction-sheet values to the cell type a template field expects.

Values in a recognisable but wrong format - a text date like 06/11/2026, a number with thousands
separators like 1,219.94 - are only rewritten when the user allowed it for that field (``Rules``).
Otherwise they are written as typed and reported as a fixable ``Issue``.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from .template import CellValue, Field

_EPOCH_DATE = "1899-12-31"  # SpreadsheetML stores a time of day on this date
_DMY = re.compile(r"(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?")
_GROUPED = re.compile(r"[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?")  # 1,219.94
_GROUPED_EU = re.compile(r"[-+]?\d{1,3}(?:\.\d{3})+,\d+|[-+]?\d+,\d{1,2}")  # 1.219,94 / 12,5
_LEADING_ZERO = re.compile(r"0\d+")


@dataclass
class Issue:
    """Something about one source value the user should know about."""
    kind: str  # not_numeric, number_format, rounded, not_date, date_format, not_time, too_long
    field: Field
    value: str
    fix: str | None = None  # the value it would be (or was) rewritten to
    row: int = 0
    applied: bool = False
    assumed: bool = False  # the day/month order was guessed

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.field.name}"


@dataclass(frozen=True)
class Rules:
    fixes: frozenset = frozenset()  # Issue.key values the user allowed to fix, or '*' for all
    date_order: str | None = None  # 'dmy', 'mdy' or None (unknown)

    def allows(self, issue: Issue) -> bool:
        return "*" in self.fixes or issue.key in self.fixes


def date_order(values) -> str | None:
    """'dmy' or 'mdy' when the text dates among ``values`` show which way round they are written."""
    dmy = mdy = False
    for v in values:
        m = _DMY.fullmatch(v.strip()) if isinstance(v, str) else None
        if not m:
            continue
        dmy |= int(m.group(1)) > 12
        mdy |= int(m.group(3)) > 12
    return "dmy" if dmy and not mdy else "mdy" if mdy and not dmy else None


def _plain_number(s: str) -> str | None:
    s = s.replace(" ", "").replace("\xa0", "")
    if _GROUPED.fullmatch(s):
        return s.replace(",", "")
    if _GROUPED_EU.fullmatch(s):
        return s.replace(".", "").replace(",", ".")
    return None


def _number(value, field: Field, rules: Rules):
    s = str(value).strip()
    if isinstance(value, str) and _LEADING_ZERO.fullmatch(s) and len(s) <= field.length and not field.decimals:
        return CellValue("String", s), None  # keep leading zeros of keys like 0010
    issue = None
    try:
        d = Decimal(s)
    except InvalidOperation:
        plain = _plain_number(s)
        if plain is None:
            return CellValue("String", s), Issue("not_numeric", field, s)
        issue = Issue("number_format", field, s, plain)
        if not rules.allows(issue):
            return CellValue("String", s), issue
        issue.applied = True
        d = Decimal(plain)
    q = d.quantize(Decimal(1).scaleb(-field.decimals))
    if issue is None and abs(q - d) > Decimal("1e-9"):
        issue = Issue("rounded", field, str(d), format(q.normalize(), "f"))
    return CellValue("Number", format(q.normalize(), "f")), issue


def _day_month_year(s: str, order: str | None):
    """((y, m, d), assumed) for '31/12/9999', '12/31/9999', '31.12.9999', '31-12-9999'."""
    m_ = _DMY.fullmatch(s)
    if not m_:
        return None
    a, b, y = int(m_.group(1)), int(m_.group(3)), int(m_.group(4))
    assumed = False
    if a > 12 or a == b:
        d, m = a, b
    elif b > 12:
        d, m = b, a
    else:
        d, m = (b, a) if order == "mdy" else (a, b)
        assumed = order is None
    try:
        date(y, m, d)
    except ValueError:
        return None
    return (y, m, d), assumed


def _date(value, field: Field, rules: Rules):
    if isinstance(value, (datetime, date)):
        return CellValue("DateTime", f"{value.year:04d}-{value.month:02d}-{value.day:02d}T00:00:00.000"), None
    s = str(value).strip()
    m_ = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s) or re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?", s)
    if m_:
        y, m, d = (int(g) for g in m_.groups())
        return CellValue("DateTime", f"{y:04d}-{m:02d}-{d:02d}T00:00:00.000"), None
    parsed = _day_month_year(s, rules.date_order)
    if parsed is None:
        return CellValue("String", s), Issue("not_date", field, s)
    (y, m, d), assumed = parsed
    fixed = f"{d:02d}-{m:02d}-{y:04d}"
    if fixed == s:
        return CellValue("String", s), None
    issue = Issue("date_format", field, s, fixed, assumed=assumed)
    if rules.allows(issue):
        issue.applied = True
        return CellValue("String", fixed), issue
    return CellValue("String", s), issue


def _time(value, field: Field, rules: Rules):
    if isinstance(value, datetime):
        value = value.time()
    if not isinstance(value, time):
        m_ = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(value).strip())
        if not m_:
            return CellValue("String", str(value)), Issue("not_time", field, str(value))
        value = time(int(m_.group(1)), int(m_.group(2)), int(m_.group(3) or 0))
    return CellValue("DateTime", f"{_EPOCH_DATE}T{value:%H:%M:%S}.000"), None


def _text(value, field: Field, rules: Rules):
    if isinstance(value, float):
        value = format(Decimal(str(value)), "f")
    elif isinstance(value, (datetime, date)):
        value = f"{value:%Y%m%d}"
    elif isinstance(value, time):
        value = f"{value:%H:%M:%S}"
    s = str(value)
    # Too long for the field: written in full anyway (SAP truncates it) and reported.
    issue = Issue("too_long", field, s) if field.length and len(s) > field.length else None
    return CellValue("String", s), issue


# Keyed by the SAP type prefix of the field spec; anything else is text.
_CONVERTERS = {"ENU": _number, "EDA": _date, "ETI": _time}


def convert(value, field: Field, rules: Rules = Rules()) -> tuple[CellValue | None, Issue | None]:
    """Return (cell, issue). ``cell`` is None for blank values (nothing to write)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return _CONVERTERS.get(field.kind, _text)(value, field, rules)
