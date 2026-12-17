from pathlib import Path

from dmc_fill import cli, convert, source, template
from dmc_fill.engine import CLEAR, Options, describe, fill_template, is_template, load_sources
from dmc_fill.template import Field


def _field(kind="ETE", length=10, decimals=0, name="F"):
    return Field(1, name, f"{kind};{length};{decimals};C;{length};{decimals}", name, False, kind, length, decimals)


# --- template ---------------------------------------------------------------------------------

def test_parse_finds_only_the_fillable_sheet(template_path):
    sheets = template.parse(template.decode(template_path.read_bytes()))
    assert [s.name for s in sheets] == ["Basic Data"]
    s = sheets[0]
    assert s.table == "S_MARA"
    assert [f.name for f in s.fields] == ["MATNR", "MAKTX", "BRGEW", "DATAB"]
    assert [f.mandatory for f in s.fields] == [True, False, False, True]
    assert s.fields[2].kind == "ENU" and s.fields[2].decimals == 3
    assert s.existing_rows == 2


def test_render_keeps_everything_outside_the_data_rows(template_path):
    text = template.decode(template_path.read_bytes())
    sheets = template.parse(text)
    out = template.render(text, sheets, {"Basic Data": [{1: template.CellValue("String", "A & B")}]})
    assert "Read me <LS>" in out  # malformed intro sheet untouched
    assert "OLD0" not in out  # old data rows replaced
    assert "A &amp; B" in out
    assert 'ss:ExpandedRowCount="9"' in out
    assert template.parse(out)[0].existing_rows == 1


def test_is_template(template_path, construction_xlsx):
    assert is_template(template_path)
    assert not is_template(construction_xlsx)


# --- source -----------------------------------------------------------------------------------

def test_load_compact_layout(construction_xlsx):
    (table,) = source.load(construction_xlsx)
    assert [c.code for c in table.columns] == ["MATNR", "MAKTX", "BRGEW", "DATAB"]
    assert [c.description for c in table.columns][0] == "Material Number"
    assert len(table.rows) == 2


def test_sniff_ignores_misleading_extension(tmp_path):
    p = tmp_path / "really_xml.xls"
    p.write_text('<?xml version="1.0"?><Workbook/>', encoding="utf-8")
    assert source._sniff(p) == "xml"


def test_bad_file_does_not_stop_the_rest(tmp_path, construction_xlsx):
    bad = tmp_path / "broken.xlsx"
    bad.write_bytes(b"PK not really a zip")
    tables, errors = load_sources([bad, construction_xlsx])
    assert len(tables) == 1
    assert errors and errors[0][0] == bad


# --- convert ----------------------------------------------------------------------------------

def test_number_with_separators_is_only_fixed_when_allowed():
    f = _field("ENU", 13, 2)
    cell, issue = convert.convert("1,219.94", f)
    assert (cell.type, cell.text, issue.kind, issue.applied) == ("String", "1,219.94", "number_format", False)
    cell, issue = convert.convert("1,219.94", f, convert.Rules(frozenset({"*"})))
    assert (cell.type, cell.text, issue.applied) == ("Number", "1219.94", True)


def test_number_rounding_and_leading_zeros():
    cell, issue = convert.convert(1.23456, _field("ENU", 13, 2))
    assert cell.text == "1.23" and issue.kind == "rounded"
    cell, issue = convert.convert("0010", _field("ENU", 4, 0))
    assert (cell.type, cell.text, issue) == ("String", "0010", None)


def test_dates():
    f = _field("EDA", 8)
    from datetime import date
    assert convert.convert(date(2026, 1, 2), f)[0].text == "2026-01-02T00:00:00.000"
    assert convert.convert("20260102", f)[0].text == "2026-01-02T00:00:00.000"
    cell, issue = convert.convert("31/12/2026", f, convert.Rules(frozenset({"*"})))
    assert (cell.text, issue.kind, issue.assumed) == ("31-12-2026", "date_format", False)
    assert convert.convert("not a date", f)[1].kind == "not_date"
    assert convert.date_order(["13/01/2026", "02/03/2026"]) == "dmy"
    assert convert.date_order(["01/13/2026"]) == "mdy"


def test_text_too_long_and_blank():
    cell, issue = convert.convert("x" * 12, _field("ETE", 10))
    assert cell.text == "x" * 12 and issue.kind == "too_long"
    assert convert.convert("   ", _field()) == (None, None)
    assert convert.convert(5.0, _field())[0].text == "5"


# --- engine end to end ------------------------------------------------------------------------

def test_fill_template_end_to_end(template_path, construction_xlsx):
    tables, _ = load_sources([construction_xlsx])
    res = fill_template(template_path, tables, Options(fixes=frozenset({"*"}), defaults={"DATAB": "20270101"}))
    (sheet,) = res.filled
    assert sheet.match.table_equal is False and len(sheet.match.columns) == 4
    assert len(sheet.rows) == 2
    assert sheet.rows[0][3].text == "1219.94"
    assert sheet.defaulted == {"DATAB": ("20270101", 1)}
    assert {i.kind for i in sheet.issues} >= {"number_format", "date_format", "too_long"}
    assert all(describe(i) for i in sheet.issues)
    out = res.render()
    assert "M-001" in out and "OLD0" not in out


def test_clear_mapping(template_path, construction_xlsx):
    tables, _ = load_sources([construction_xlsx])
    res = fill_template(template_path, tables, Options(mapping={"Basic Data": CLEAR}))
    assert res.sheets[0].cleared
    assert template.parse(res.render())[0].existing_rows == 0


def test_cli_run_writes_output_and_report(tmp_path: Path, template_path, construction_xlsx):
    out = tmp_path / "output"
    text = cli.run(tmp_path, out)
    assert (out / "Material.xml").exists()
    assert (out / "fill_report.md").read_text(encoding="utf-8") == text
    assert "Basic Data" in text and "construction.xlsx" in text
    assert "Read me" in template_path.read_text(encoding="utf-8")  # original untouched
