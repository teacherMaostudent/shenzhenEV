#!/usr/bin/env python
"""Headless-safe replacement for the old tkinter/EPS map exporter.

The previous tkinter Canvas route required a GUI event loop and produced fragile
EPS output for CJK labels. This compatibility entry point now uses the shared
headless Matplotlib publication pipeline.
"""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma.publication_figures import generate_map_compat_figures


if __name__ == "__main__":
    outputs = generate_map_compat_figures(ROOT / "outputs_full_system" / "figures")
    print("Generated headless publication map figures:")
    for output in outputs:
        print(f"  {output}")
