"""``python -m dmc_fill <folder>`` runs the command line; with no arguments it opens the desktop app."""

import sys

if len(sys.argv) > 1:
    from .cli import main
else:
    from .gui import main

main()
