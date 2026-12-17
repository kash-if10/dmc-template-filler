"""Desktop app: an embedded web view (Edge WebView2) over the fill engine.

The page (ui/index.html) talks to ``Api`` through ``window.pywebview.api``. Files arrive by the
Add buttons (native open dialog) or by drag and drop; output is only written where the user
chooses in a native Save As dialog.
"""

import sys
from collections import defaultdict
from pathlib import Path

import webview
from webview.dom import DOMEventHandler

from .engine import CLEAR, FIXABLE, SKIP, Options, describe, fill_template, is_template, load_sources
from .matcher import source_id

AUTO = "__auto__"  # mapping choice: let the matcher decide
SOURCE_EXT = (".xlsx", ".xlsm", ".xls", ".xml")
SEVERITY = {"date_format": "fix", "number_format": "fix", "not_date": "warn", "not_time": "warn",
            "not_numeric": "warn", "rounded": "info", "too_long": "info"}


def _ui_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent))
    return base / "dmc_fill" / "ui"


def _first(result):
    """create_file_dialog returns a str, a tuple, or None depending on dialog and platform."""
    if not result:
        return None
    return result if isinstance(result, str) else result[0]


class Api:
    def __init__(self):
        self._window = None
        self._files = {"src": [], "tpl": []}
        self._results = []

    def _add(self, kind: str, paths) -> list[str]:
        """Add paths to a list; returns messages for files that were refused."""
        refused = []
        for p in map(Path, paths):
            if p in self._files[kind]:
                continue
            if kind == "src" and p.suffix.lower() not in SOURCE_EXT:
                refused.append(f"{p.name}: not an Excel or XML file")
            elif kind == "tpl" and not is_template(p):
                refused.append(f"{p.name}: not a DMC migration template (no sheet with the DMC header rows)")
            else:
                self._files[kind].append(p)
        self._results = []
        return refused

    def state(self):
        return {k: [{"name": p.name, "path": str(p), "ext": p.suffix.lower().lstrip(".")} for p in v]
                for k, v in self._files.items()}

    def pick(self, kind: str):
        types = (("Construction sheets (*.xlsx;*.xlsm;*.xls;*.xml)", "All files (*.*)") if kind == "src"
                 else ("DMC templates (*.xml)", "All files (*.*)"))
        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=types)
        refused = self._add(kind, paths or [])
        return {"state": self.state(), "refused": refused}

    def remove(self, kind: str, index: int):
        del self._files[kind][index]
        self._results = []
        return self.state()

    def clear(self):
        self._files = {"src": [], "tpl": []}
        self._results = []
        return self.state()

    def on_drop(self, kind: str, event):
        paths = [f["pywebviewFullPath"] for f in event.get("dataTransfer", {}).get("files", [])
                 if f.get("pywebviewFullPath")]
        refused = self._add(kind, paths)
        self._window.evaluate_js(f"window.app.dropped({_json({'state': self.state(), 'refused': refused})})")

    def generate(self, options=None):
        """options: {"templates": {index: {"fixes": [...], "mapping": {sheet: choice}}}, "defaults": {field: value}}"""
        options = options or {}
        tables, errors = load_sources(self._files["src"])
        defaults = {k: v for k, v in (options.get("defaults") or {}).items() if str(v).strip()}
        per = options.get("templates") or {}
        self._results = []
        for i, p in enumerate(self._files["tpl"]):
            o = per.get(str(i)) or per.get(i) or {}
            opts = Options(frozenset(o.get("fixes") or ()),
                           {k: v for k, v in (o.get("mapping") or {}).items() if v != AUTO},
                           defaults)
            self._results.append(fill_template(p, tables, opts))
        out = {"errors": [f"{p.name}: {e}" for p, e in errors],
               "tables": len(tables),
               "templates": [],
               "sources": [{"id": source_id(t), "file": t.file.name, "sheet": t.sheet, "rows": len(t.rows)}
                           for t in tables]}
        for i, res in enumerate(self._results):
            out["templates"].append({"index": i, "name": res.path.name, "filled": bool(res.filled),
                                     "sheets": [self._sheet(s) for s in res.sheets],
                                     "rows": sum(len(s.rows) for s in res.filled)})
        return out

    @staticmethod
    def _sheet(s):
        base = {"name": s.sheet.name, "table": s.sheet.table, "existing": s.sheet.existing_rows,
                "fields": len(s.sheet.fields)}
        if s.cleared:
            return {**base, "state": "cleared", "choice": CLEAR}
        if not s.match:
            return {**base, "state": "none", "choice": SKIP}
        m = s.match
        groups = defaultdict(list)
        for issue in s.issues:
            groups[issue.key].append(issue)
        issues, fixable = [], []
        for key, v in groups.items():
            first = v[0]
            sev = "done" if first.applied else SEVERITY[first.kind]
            issues.append({"kind": first.kind, "field": first.field.name, "severity": sev, "count": len(v),
                           "rows": [x.row for x in v[:8]], "message": describe(first)})
            if first.kind in FIXABLE:
                fixable.append({"key": f"{s.sheet.name}|{key}", "field": first.field.name, "kind": first.kind,
                                "count": len(v), "value": first.value, "fix": first.fix,
                                "applied": first.applied, "assumed": any(x.assumed for x in v)})
        issues.sort(key=lambda x: ("warn", "fix", "done", "info").index(x["severity"]))
        return {**base, "state": "matched", "choice": source_id(m.source) if m.manual else AUTO,
                "source_id": source_id(m.source), "source": m.source.file.name, "source_sheet": m.source.sheet,
                "manual": m.manual, "rows": len(s.rows), "mapped": len(m.columns),
                "by_name": sum(1 for v in m.via.values() if v == "name"),
                "by_desc": sum(1 for v in m.via.values() if v == "description"),
                "on": "your mapping" if m.manual else "table name" if m.table_equal else "field names",
                "blanks": s.blanks, "defaulted": {k: list(v) for k, v in s.defaulted.items()},
                "unmapped": [c.code or c.description or str(c.col) for c in m.unmapped],
                "ambiguous": m.also_matches, "notes": m.notes, "issues": issues,
                "fixable": fixable}

    def save(self, index: int):
        res = self._results[index]
        downloads = Path.home() / "Downloads"
        target = _first(self._window.create_file_dialog(
            webview.FileDialog.SAVE, directory=str(downloads if downloads.is_dir() else Path.home()),
            save_filename=res.path.name, file_types=("XML files (*.xml)",)))
        if not target:
            return {"cancelled": True}
        target = Path(target)
        if target.suffix.lower() != ".xml":
            target = target.with_name(target.name + ".xml")
        if target.resolve() == res.path.resolve():
            return {"error": "That is the original template. Choose another name or folder so it is not overwritten."}
        target.write_bytes(res.render().encode("utf-8"))
        return {"saved": str(target)}


def _json(obj) -> str:
    import json

    return json.dumps(obj)


def _bind_drop(window, api):
    for kind in ("src", "tpl"):
        zone = window.dom.get_element(f"#zone-{kind}")
        zone.events.drop += DOMEventHandler(lambda e, k=kind: api.on_drop(k, e), True, True)


def main():
    api = Api()
    html = (_ui_dir() / "index.html").read_text(encoding="utf-8")
    window = webview.create_window("DMC Template Filler", html=html, js_api=api, maximized=True,
                                   min_size=(1000, 640), background_color="#F4F4F5")
    api._window = window
    window.events.loaded += lambda: _bind_drop(window, api)
    webview.start(gui="edgechromium")
