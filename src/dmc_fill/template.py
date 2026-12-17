"""Read and write SAP DMC migration templates (SpreadsheetML 2003 ``.xml``).

SAP's templates are not always well-formed XML (the Introduction sheet can hold bare
``<LS>`` tags), so sheets are edited as text: only the data rows of a sheet are replaced
and every other byte of the file is left as delivered.

Every fillable sheet starts with the same 8 header rows:
  1 title, 2 version, 3 spacer, 4 SAP structure (table) name, 5 field names,
  6 type specs (e.g. ``ETE;80;0;C;80;0``), 7 group captions, 8 field descriptions.
"""

import re
from dataclasses import dataclass
from html import unescape
from xml.sax.saxutils import escape

HEADER_ROWS = 8

TYPE_SPEC = re.compile(r"^(E[A-Z]{2});(\d+);(\d+);\w;\d+;\d+$")
TABLE_NAME = re.compile(r"^[A-Z][A-Z0-9_/]*$")

_WORKSHEET = re.compile(r'<Worksheet\b[^>]*?\bss:Name="([^"]*)"[^>]*>')
_ROW = re.compile(r"<Row\b[^>]*/>|<Row\b[^>]*>.*?</Row>", re.S)
_CELL = re.compile(r"<Cell\b([^>]*?)(?:/>|>(.*?)</Cell>)", re.S)
_DATA = re.compile(r"<Data\b[^>]*>(.*?)</Data>", re.S)
_TAG = re.compile(r"<[^>]+>")


@dataclass
class Field:
    col: int
    name: str
    spec: str
    description: str
    mandatory: bool
    kind: str  # SAP type prefix: ETE (text), ENU (number), EDA (date), ETI (time)
    length: int
    decimals: int


@dataclass
class Sheet:
    name: str
    table: str
    fields: list[Field]
    existing_rows: int
    _body: tuple[int, int]  # text span of the data rows (after the header)
    _table_tag: tuple[int, int]  # text span of the opening <Table ...> tag


@dataclass
class CellValue:
    type: str  # SpreadsheetML type: String, Number, DateTime
    text: str


def cells(row_xml: str) -> dict[int, str]:
    """Map 1-based column -> text for the cells of one ``<Row>``."""
    out = {}
    col = 0
    for m in _CELL.finditer(row_xml):
        attrs, body = m.group(1), m.group(2) or ""
        idx = re.search(r'ss:Index="(\d+)"', attrs)
        col = int(idx.group(1)) if idx else col + 1
        data = _DATA.search(body)
        if data:
            out[col] = unescape(_TAG.sub("", data.group(1)))
        span = re.search(r'ss:MergeAcross="(\d+)"', attrs)
        if span:
            col += int(span.group(1))
    return out


def description_title(text: str) -> tuple[str, bool]:
    """('Plant', True) for 'Plant*\\n\\nKey uniquely ...'."""
    title = text.replace("\r", "").split("\n")[0].split("  ")[0].strip()
    mandatory = title.endswith("*")
    return title.rstrip("*").strip(), mandatory


def decode(raw: bytes) -> str:
    return raw.decode("utf-8")


def parse(text: str) -> list[Sheet]:
    """Find the fillable sheets (those with the 8-row DMC header) in a template."""
    sheets = []
    for ws in _WORKSHEET.finditer(text):
        t0 = text.find("<Table", ws.end())
        t_end = text.find("</Table>", t0)
        if t0 < 0 or t_end < 0:
            continue
        tag_end = text.find(">", t0) + 1
        rows = list(_ROW.finditer(text, tag_end, t_end))
        if len(rows) < HEADER_ROWS:
            continue
        head = [cells(r.group(0)) for r in rows[:HEADER_ROWS]]
        table, names, specs, descs = head[3].get(1, "").strip(), head[4], head[5], head[7]
        if not TABLE_NAME.match(table) or not names:
            continue
        if not all(TYPE_SPEC.match(specs.get(c, "")) for c in names):
            continue
        fields = []
        for col in sorted(names):
            m = TYPE_SPEC.match(specs[col])
            title, mandatory = description_title(descs.get(col, ""))
            fields.append(Field(col, names[col].strip(), specs[col], title, mandatory,
                                m.group(1), int(m.group(2)), int(m.group(3))))
        existing = sum(1 for r in rows[HEADER_ROWS:]
                       if any(v.strip() for v in cells(r.group(0)).values()))
        sheets.append(Sheet(unescape(ws.group(1)), table, fields, existing,
                            (rows[HEADER_ROWS - 1].end(), t_end), (t0, tag_end)))
    return sheets


def _render_row(row: dict[int, CellValue], eol: str) -> str:
    parts = [f'   <Row ss:AutoFitHeight="0">{eol}']
    prev = 0
    for col in sorted(row):
        index = f' ss:Index="{col}"' if col != prev + 1 else ""
        value = row[col]
        body = escape(value.text).replace("\r\n", "\n").replace("\n", "&#10;")
        parts.append(f'    <Cell{index}><Data ss:Type="{value.type}">{body}</Data></Cell>{eol}')
        prev = col
    parts.append(f"   </Row>{eol}")
    return "".join(parts)


def render(text: str, sheets: list[Sheet], data: dict[str, list[dict[int, CellValue]]]) -> str:
    """Return ``text`` with the data rows of the sheets named in ``data`` replaced."""
    eol = "\r\n" if "\r\n" in text else "\n"
    # Work from the end of the file backwards so earlier offsets stay valid.
    for sheet in sorted((s for s in sheets if s.name in data), key=lambda s: -s._body[0]):
        rows = data[sheet.name]
        body = eol + "".join(_render_row(r, eol) for r in rows) + "  "
        start, end = sheet._body
        t0, tag_end = sheet._table_tag
        tag = re.sub(r'ss:ExpandedRowCount="\d+"',
                     f'ss:ExpandedRowCount="{HEADER_ROWS + len(rows)}"', text[t0:tag_end])
        text = text[:t0] + tag + text[tag_end:start] + body + text[end:]
    return text
