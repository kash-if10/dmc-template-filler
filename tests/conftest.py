"""Shared fixtures: a minimal DMC template and construction workbooks built on the fly."""

from pathlib import Path

import openpyxl
import pytest

# (field name, type spec, description) for the one fillable sheet of the sample template
FIELDS = [
    ("MATNR", "ETE;40;0;C;40;0", "Material Number*"),
    ("MAKTX", "ETE;10;0;C;10;0", "Material Description"),
    ("BRGEW", "ENU;13;3;P;7;3", "Gross Weight"),
    ("DATAB", "EDA;8;0;D;8;0", "Valid From*"),
]


def _cell(text: str, index: int | None = None) -> str:
    idx = f' ss:Index="{index}"' if index else ""
    return f'<Cell{idx}><Data ss:Type="String">{text}</Data></Cell>'


def template_xml(fields=FIELDS, data_rows=0) -> str:
    def row(cells):
        return "   <Row>" + "".join(cells) + "</Row>\n"

    head = [
        row([_cell("Source data for Material")]),
        row([_cell("Version SAP S/4HANA 2023")]),
        row([]),
        row([_cell("S_MARA")]),
        row([_cell(n) for n, _, _ in fields]),
        row([_cell(s) for _, s, _ in fields]),
        row([_cell("Key")]),
        row([_cell(d) for _, _, d in fields]),
    ]
    body = [row([_cell(f"OLD{i}")]) for i in range(data_rows)]
    return (
        '<?xml version="1.0"?>\n'
        '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"'
        ' xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">\n'
        ' <Worksheet ss:Name="Introduction"><Table><Row>' + _cell("Read me <LS>") + "</Row></Table></Worksheet>\n"
        ' <Worksheet ss:Name="Basic Data">\n'
        f'  <Table ss:ExpandedColumnCount="{len(fields)}" ss:ExpandedRowCount="{8 + data_rows}">\n'
        + "".join(head) + "".join(body) +
        "  </Table>\n </Worksheet>\n</Workbook>\n"
    )


@pytest.fixture
def template_path(tmp_path: Path) -> Path:
    p = tmp_path / "Material.xml"
    p.write_text(template_xml(data_rows=2), encoding="utf-8")
    return p


@pytest.fixture
def construction_xlsx(tmp_path: Path) -> Path:
    """Compact layout: descriptions in row 1, SAP field names in row 2, data from row 3."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Basic Data"
    ws.append(["Material Number", "Material Description", "Gross Weight", "Valid From"])
    ws.append(["MATNR", "MAKTX", "BRGEW", "DATAB"])
    ws.append(["M-001", "Bolt", "1,219.94", "31/12/2026"])
    ws.append(["M-002", "A very long text", 2.5, None])
    p = tmp_path / "construction.xlsx"
    wb.save(p)
    return p
