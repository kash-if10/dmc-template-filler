# DMC Template Filler

Fill **SAP S/4HANA Data Migration Cockpit (DMC)** migration templates from the Excel
"construction sheets" a project team actually works in â€” without copy-pasting column by column.

You give it one or more construction workbooks and one or more DMC templates (`.xml`,
SpreadsheetML 2003). It works out which source tab belongs to which template sheet, which
column belongs to which field, converts values to the types DMC expects, and writes a filled
copy of each template plus a report of everything it did and everything you should check.
**The original templates are never modified.**

## Features

- **Automatic sheet matching** â€“ by SAP structure name (e.g. `S_MARA`), then sheet name, then
  how many columns land on template fields. Sub-sheets that only share key fields are not
  confused with each other (see `matcher.py`).
- **Column matching** by SAP field name (`MATNR`, `S4 INFNR`, `INFNR (legacy)` â€¦) and, for
  columns without one, by field description.
- **Two source layouts** â€“ SAP style (structure name / field names / type specs / descriptions
  in the header) and compact (descriptions in row 1, field names in row 2).
- **Reads** `.xlsx`, `.xlsm`, `.xls` and SpreadsheetML `.xml` â€” detected from the content, not
  the extension.
- **Type conversion** per template field: numbers (rounded to the field's decimals, leading
  zeros of keys kept), dates, times, text (length checked).
- **Safe fixes, only when you allow them** â€“ `31/12/2026 â†’ 31-12-2026`,
  `1,219.94 â†’ 1219.94`. Otherwise values are written as typed and reported.
- **Mandatory field defaults** â€“ fill blank mandatory cells with a value you choose.
- **Byte-preserving output** â€“ only the data rows of filled sheets are replaced; every other
  byte of SAP's (not always well-formed) template is kept as delivered.
- **Desktop app** (Edge WebView2) with drag & drop, per-sheet manual mapping and a review of
  issues, and a **command line** for batch runs.

## Download

Get `DMC-Template-Filler.exe` from the [latest release](https://github.com/kash-if10/dmc-template-filler/releases/latest) (Windows 10/11,
needs the Microsoft Edge WebView2 runtime, which Windows 11 ships with). No installation needed.

## Run from source

Requires Python 3.10+.

```powershell
git clone https://github.com/kash-if10/dmc-template-filler.git
cd dmc-template-filler
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[gui,dev]"

dmc-fill-gui                     # desktop app
dmc-fill "C:\path\to\folder"     # command line
```

### Command line

```
dmc-fill <folder> [-o <output folder>] [--fix-formats] [--default FIELD=VALUE ...]
```

Every Excel file in `<folder>` is read as a construction workbook and every `.xml` as a DMC
template. Filled templates and `fill_report.md` go to `<folder>/output` unless `-o` is given.

| Option | Meaning |
| --- | --- |
| `-o, --output` | Output folder (default `<folder>/output`) |
| `--fix-formats` | Convert values in a format DMC rejects (`31/12/9999 â†’ 31-12-9999`, `1,219.94 â†’ 1219.94`) |
| `--default FIELD=VALUE` | Value for a mandatory field on rows that leave it blank, e.g. `--default RUN_ID=308`. Repeatable. |

## How it works

```
construction sheets â”€â”€â–º source.py   locate header rows, read data rows
                                   â”‚
DMC template (.xml) â”€â”€â–º template.py find sheets with the 8-row DMC header
                                   â”‚
                        matcher.py  source table â†” template sheet, column â†” field
                                   â”‚
                        convert.py  value â†’ cell of the field's type (+ issues)
                                   â”‚
                        engine.py   orchestrates; builds filled XML in memory
                                   â”‚
              cli.py / gui.py  â”€â”€â–º write files / report (CLI) or Save As dialog (app)
```

| Module | Responsibility |
| --- | --- |
| `template.py` | Parse and re-render SpreadsheetML templates as text |
| `source.py` | Load construction sheets in any supported format and find header/data rows |
| `matcher.py` | Score and choose the source table and column mapping for each template sheet |
| `convert.py` | Convert values by SAP field type; report `Issue`s; apply allowed fixes (`Rules`) |
| `engine.py` | `fill_template()`, `load_sources()`, options, results and issue descriptions |
| `cli.py` | Command line and Markdown report |
| `gui.py` + `ui/index.html` | Desktop app (pywebview) |

## Build the .exe

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

Produces `dist\DMC Template Filler.exe` (PyInstaller, one file, no console).

## Contributing

Contributions are welcome â€” see [CONTRIBUTING.md](CONTRIBUTING.md). Please **never commit real
templates or construction sheets**: they usually contain customer data. Build test inputs
synthetically as in `tests/conftest.py`.

## License

[MIT](LICENSE) Â© 2026 Kashif Equbal
