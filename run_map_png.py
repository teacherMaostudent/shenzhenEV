#!/usr/bin/env python
"""Backward-compatible PNG map exporter.

The former Pillow/ImageDraw implementation has been retired because it could
not provide anti-aliased vector-quality output or reliable CJK typography. This
script now calls the shared publication pipeline, which writes PNG, PDF and SVG
versions from the same Matplotlib figures.
"""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma.publication_figures import generate_map_compat_figures


if __name__ == "__main__":
    outputs = generate_map_compat_figures(ROOT / "outputs_full_system" / "figures")
    print("Generated anti-aliased PNG/PDF/SVG map figures:")
    for output in outputs:
        print(f"  {output}")
