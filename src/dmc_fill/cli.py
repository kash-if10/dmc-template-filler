"""Fill DMC XML templates from construction sheets.

    python -m dmc_fill "<folder>" [-o <output folder>] [--fix-formats] [--default FIELD=VALUE ...]

Every Excel file (.xlsx, .xlsm, .xls) in the folder is a construction workbook and every ``.xml``
a DMC template. Filled templates and ``fill_report.md`` are written to the output folder
(default ``<folder>/output``); the originals are never modified.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

from .engine import Options, TemplateResult, describe, fill_template, load_sources


def report(results: list[TemplateResult], tables, errors, title: str = "") -> str:
    lines = [f"# DMC template fill{' - ' + title if title else ''}", ""]
    lines += [f"- **{p.name}**: could not be read ({e})" for p, e in errors]
    lines += [f"Construction sheets read: {len(tables)} ({', '.join(sorted({t.file.name for t in tables}))})", ""]
    for res in results:
        lines += [f"## {res.path.name}", ""]
        for s in res.sheets:
            sheet, match = s.sheet, s.match
            if s.cleared:
                lines.append(f"- **{sheet.name}** ({sheet.table}): emptied ({sheet.existing_rows} rows removed)")
                continue
            if not match:
                lines.append(f"- **{sheet.name}** ({sheet.table}): no construction data - left unchanged"
                             + (f" ({sheet.existing_rows} existing rows kept)" if sheet.existing_rows else ""))
                continue
            by = Counter(match.via.values())
            lines.append(f"- **{sheet.name}** ({sheet.table}) <- `{match.source.file.name}` "
                         f"[{match.source.sheet}]: {len(s.rows)} rows, {len(match.columns)}/{len(sheet.fields)} fields "
                         f"({by['name']} by field name, {by['description']} by description; matched on "
                         f"{'table name' if match.table_equal else 'field names'})")
            if match.manual:
                lines.append("  - mapped by hand")
            if sheet.existing_rows:
                lines.append(f"  - replaced {sheet.existing_rows} rows already in the template")
            for name, (value, n) in s.defaulted.items():
                lines.append(f"  - {name} set to '{value}' on {n} rows that had no value")
            if match.source.skipped_rows:
                lines.append(f"  - ignored repeated header row(s) at source row {match.source.skipped_rows}")
            if match.also_matches:
                lines.append(f"  - ambiguous, also fits: {', '.join(match.also_matches)} (not used)")
            if match.unmapped:
                lines.append("  - source columns with no template field: "
                             + ", ".join(c.code or c.description or str(c.col) for c in match.unmapped))
            if s.blanks:
                lines.append("  - MANDATORY fields left blank: "
                             + ", ".join(f"{k} ({n} of {len(s.rows)} rows)" for k, n in s.blanks.items()))
            lines += [f"  - note: {n}" for n in match.notes]
            lines += [f"  - warning: row {i.row}: {describe(i)}" for i in s.issues[:10]]
            if len(s.issues) > 10:
                lines.append(f"  - ... and {len(s.issues) - 10} more warnings")
        if not res.sheets:
            lines.append("- no fillable sheets found")
        lines.append("")
    return "\n".join(lines)


def run(folder: Path, out: Path, opts: Options = Options()) -> str:
    excel = [f for f in sorted(folder.iterdir())
             if f.suffix.lower() in (".xlsx", ".xlsm", ".xls") and not f.name.startswith("~$")]
    tables, errors = load_sources(excel)
    results = [fill_template(p, tables, opts) for p in sorted(folder.glob("*.xml"))]
    out.mkdir(parents=True, exist_ok=True)
    for res in results:
        if res.filled:
            (out / res.path.name).write_bytes(res.render().encode("utf-8"))
    text = report(results, tables, errors, folder.name)
    (out / "fill_report.md").write_text(text, encoding="utf-8")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dmc_fill", description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", type=Path)
    ap.add_argument("-o", "--output", type=Path, help="output folder (default: <folder>/output)")
    ap.add_argument("--fix-formats", "--fix-dates", action="store_true",
                    help="convert values in a format DMC rejects (31/12/9999 -> 31-12-9999, 1,219.94 -> 1219.94)")
    ap.add_argument("--default", action="append", default=[], metavar="FIELD=VALUE",
                    help="value for a mandatory field on rows that leave it blank, e.g. RUN_ID=308")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    opts = Options(fixes=frozenset({"*"}) if args.fix_formats else frozenset(),
                   defaults=dict(d.split("=", 1) for d in args.default if "=" in d))
    print(run(args.folder, args.output or args.folder / "output", opts))
