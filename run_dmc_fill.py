"""PyInstaller entry point (the package's own __main__ uses relative imports)."""
import sys

if len(sys.argv) > 1:
    from dmc_fill.cli import main
else:
    from dmc_fill.gui import main

main()
