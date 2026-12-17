# Contributing

Thanks for helping improve the DMC Template Filler.

## Getting started

```powershell
git clone https://github.com/<your-username>/dmc-template-filler.git
cd dmc-template-filler
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[gui,dev]"
pytest
```

## Workflow

1. Open an issue first for anything larger than a small fix, so the approach can be agreed.
2. Create a branch from `main` (`feature/…` or `fix/…`).
3. Add or update tests in `tests/` for every behaviour change.
4. Run `pytest` locally; CI runs it on Windows and Linux for every pull request.
5. Open a pull request describing **what** changed and **why**, and how you tested it.

## Ground rules

- **No real data in the repo.** DMC templates and construction sheets usually contain customer
  or personal data. Reproduce problems with synthetic files (see `tests/conftest.py`), and
  anonymise anything you paste into an issue.
- **Templates are edited as text, on purpose.** SAP's SpreadsheetML is not always well-formed,
  so `template.py` only replaces the data rows of a sheet and leaves every other byte alone.
  Don't switch it to an XML parser.
- **Never rewrite a user's value silently.** A value in the wrong format is converted only when
  the user allowed that fix (`convert.Rules`); otherwise it is written as typed and reported as
  an `Issue`.
- Keep the engine free of UI code: `engine.py` builds results in memory; `cli.py` and `gui.py`
  decide where output goes.
- Style: standard PEP 8, type hints on public functions, docstrings that explain *why*.

## Ideas for enhancements

- Support for more SAP field types and date/number locales
- Mapping profiles that can be saved and reused per migration object
- Export the review (issues, mapping) to Excel
- More source layouts and better header detection
- Packaging for macOS/Linux (pywebview supports them; the app currently targets Edge WebView2)
