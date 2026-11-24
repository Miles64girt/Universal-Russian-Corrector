"""Entry point for Universal Russian Corrector.

Run from sources:
    python main.py

The application is Windows-only.  The import below is deliberately guarded so
that the pure-Python correction engine can still be tested on other platforms.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Universal Russian Corrector поддерживает только Windows 10/11.")
    from urc.app import main

    raise SystemExit(main())
