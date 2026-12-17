"""Read construction sheets (.xlsx, .xls, SpreadsheetML .xml) and locate their header and data rows.

Two layouts occur in practice:
  * SAP style: structure name in row 4, field names in row 5, type specs in row 6,
    descriptions in row 8, data from row 9.
  * Compact: descriptions in row 1, field names in row 2, data from row 3.
Sheets with no row of SAP field names fall back to the first text row as description header.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, time
from html import unescape
from pathlib import Path

import openpyxl

from .template import TABLE_NAME, TYPE_SPEC, description_title

SCAN_ROWS = 12  # header rows are looked for in the first SCAN_ROWS rows of a sheet
_CODE = re.compile(r"^[A-Z][A-Z0-9_/]{1,29}$")  # an SAP field name, e.g. MATNR


@dataclass
class Column:
    col: int  # 1-based
    code: str | None  # SAP field name
    description: str | None


@dataclass
class SourceTable:
    file: Path
    sheet: str
    table: str | None  # SAP structure name, when the sheet states one
    columns: list[Column]
    rows: list[tuple]
    skipped_rows: list[int] = field(default_factory=list)  # 1-based, repeated header rows

    def has_values(self, col: int) -> bool:
        return any(col - 1 < len(r) and r[col - 1] not in (None, "") and str(r[col - 1]).strip() != ""
                   for r in self.rows)


def _text(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def _is_code_row(row) -> bool:
    nonblank = [v for v in row if _text(v) or (v is not None and not isinstance(v, str))]
    codes = sum(1 for v in nonblank
                if (isinstance(v, str) and _CODE.match(v.strip()) and "_" in v)
                or (isinstance(v, str) and re.fullmatch(r"[A-Z]{5,}[A-Z0-9]*", v.strip() or "-")))
    return codes >= 3 and codes >= 0.8 * len(nonblank)


def _locate(grid: list[tuple]):
    """Return (code_row, desc_row, type_row) as 0-based indexes (None if absent)."""
    head = grid[:SCAN_ROWS]
    code_row = best = None
    for i, row in enumerate(head):
        nonblank = [v for v in row if _text(v)]
        codes = sum(1 for v in nonblank if _CODE.match(_text(v)))
        if codes >= 3 and codes >= 0.8 * len(nonblank) and (best is None or codes > best):
            code_row, best = i, codes
    type_row = next((i for i, row in enumerate(head)
                     if sum(1 for v in row if TYPE_SPEC.match(_text(v))) >= 3), None)
    desc_row, desc_best = None, 0
    for i, row in enumerate(head):
        if i in (code_row, type_row):
            continue
        n = sum(1 for v in row if _text(v))
        if n > desc_best:
            desc_row, desc_best = i, n
    if code_row is not None:
        if desc_best < 0.5 * best:
            desc_row = None
    else:
        desc_row = desc_row if desc_best >= 3 else None
    return code_row, desc_row, type_row


SUPPORTED = (".xlsx", ".xlsm", ".xls", ".xml")


def _grids_xlsx(path: Path):
    wb = openpyxl.load_workbook(path, data_only=True)
    for ws in wb.worksheets:
        yield ws.title, [tuple(r) for r in ws.iter_rows(values_only=True)]


def _grids_xls(path: Path):
    import xlrd

    book = xlrd.open_workbook(str(path))
    for sh in book.sheets():
        grid = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                ctype, value = sh.cell_type(r, c), sh.cell_value(r, c)
                if ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
                    value = None
                elif ctype == xlrd.XL_CELL_DATE:
                    value = xlrd.xldate_as_datetime(value, book.datemode)
                    if value.year <= 1900:  # a time of day without a date
                        value = value.time()
                elif ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(value)
                row.append(value)
            grid.append(tuple(row))
        yield sh.name, grid


_XML_ROW = re.compile(r"<(?:ss:)?Row\b([^>]*?)(?:/>|>(.*?)</(?:ss:)?Row>)", re.S)
_XML_CELL = re.compile(r"<(?:ss:)?Cell\b([^>]*?)(?:/>|>(.*?)</(?:ss:)?Cell>)", re.S)
_XML_DATA = re.compile(r"<(?:ss:)?Data\b([^>]*)>(.*?)</(?:ss:)?Data>", re.S)
_XML_SHEET = re.compile(r'<(?:ss:)?Worksheet\b[^>]*?\bss:Name="([^"]*)"[^>]*>(.*?)</(?:ss:)?Worksheet>', re.S)
_TAG = re.compile(r"<[^>]+>")


def _xml_value(kind: str, text: str):
    if kind == "Number":
        try:
            return float(text)
        except ValueError:
            return text
    if kind == "DateTime":
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})", text)
        if m:
            y, mo, d, h, mi, s = (int(g) for g in m.groups())
            if y <= 1900:  # a time of day without a date
                return time(h, mi, s)
            return datetime(y, mo, d, h, mi, s)
    if kind == "Boolean":
        return text.strip() == "1"
    return text


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            pass
    return raw.decode("utf-8", errors="replace")


def _grids_xml(path: Path):
    """SpreadsheetML 2003 (what DMC templates and 'Save as XML Spreadsheet 2003' produce).

    Read as text rather than with an XML parser because SAP's files are not always well-formed.
    """
    text = _decode(path.read_bytes())
    for ws in _XML_SHEET.finditer(text):
        grid = []
        for row in _XML_ROW.finditer(ws.group(2)):
            ridx = re.search(r'ss:Index="(\d+)"', row.group(1))
            while ridx and len(grid) < int(ridx.group(1)) - 1:
                grid.append(())
            cells, col = {}, 0
            for cell in _XML_CELL.finditer(row.group(2) or ""):
                attrs, body = cell.group(1), cell.group(2) or ""
                idx = re.search(r'ss:Index="(\d+)"', attrs)
                col = int(idx.group(1)) if idx else col + 1
                data = _XML_DATA.search(body)
                if data:
                    kind = (re.search(r'ss:Type="(\w+)"', data.group(1)) or [None, "String"])[1]
                    text_ = unescape(_TAG.sub("", data.group(2)))
                    cells[col] = _xml_value(kind, text_)
                span = re.search(r'ss:MergeAcross="(\d+)"', attrs)
                if span:
                    col += int(span.group(1))
            grid.append(tuple(cells.get(c) for c in range(1, max(cells, default=0) + 1)))
        yield unescape(ws.group(1)), grid


def _sniff(path: Path) -> str:
    """Decide the real format from the content, since extensions lie (an .xls that is really XML)."""
    with open(path, "rb") as fh:
        head = fh.read(512)
    if head.startswith(b"PK"):
        return "xlsx"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return "xls"
    if b"<?xml" in head or b"<Workbook" in head or head.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):
        return "xml"
    suffix = path.suffix.lower()
    return "xml" if suffix == ".xml" else "xls" if suffix == ".xls" else "xlsx"


def load(path: Path) -> list[SourceTable]:
    grids = {"xlsx": _grids_xlsx, "xls": _grids_xls, "xml": _grids_xml}[_sniff(path)](path)
    tables = []
    for title, grid in grids:
        if not grid:
            continue
        code_row, desc_row, type_row = _locate(grid)
        if code_row is None and desc_row is None:
            continue
        table = None
        if code_row is not None:
            # SAP layout: a lone structure name (e.g. S_MARA) in column A above the field names
            for row in grid[:code_row]:
                nonblank = [_text(v) for v in row if _text(v)]
                if len(nonblank) == 1 and TABLE_NAME.match(nonblank[0]) and _text(row[0]) == nonblank[0]:
                    table = nonblank[0]
        width = max(len(r) for r in grid)
        columns = []
        for c in range(width):
            code = _text(grid[code_row][c]) if code_row is not None and c < len(grid[code_row]) else ""
            desc = ""
            if desc_row is not None and c < len(grid[desc_row]):
                desc, _ = description_title(_text(grid[desc_row][c]))
            if not code and not desc:
                continue
            columns.append(Column(c + 1, code or None, desc or None))
        first = max(i for i in (code_row, desc_row, type_row) if i is not None) + 1
        header_codes = grid[code_row] if code_row is not None else None
        rows, skipped = [], []
        for i, row in enumerate(grid[first:], start=first + 1):
            if not any(_text(v) or (v is not None and not isinstance(v, str)) for v in row):
                continue
            # Header rows repeated further down (e.g. after a page break) are not data.
            if header_codes is not None:
                repeated = sum(1 for a, b in zip(row, header_codes) if _text(a) and _text(a) == _text(b)) >= 3
            else:
                repeated = _is_code_row(row)
            if repeated:
                skipped.append(i)
                continue
            rows.append(row)
        tables.append(SourceTable(path, title, table, columns, rows, skipped))
    return tables
