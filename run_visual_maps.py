#!/usr/bin/env python
"""Generate publication-quality map and POI figures.

This entry point is kept for backward compatibility. It now delegates to the
shared Matplotlib publication pipeline instead of maintaining a separate style,
hard-coded labels and duplicate coordinate mapping logic.
"""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma.publication_figures import generate_map_compat_figures


if __name__ == "__main__":
    outputs = generate_map_compat_figures(ROOT / "outputs_full_system" / "figures")
    print("Generated publication map figures:")
    for output in outputs:
        print(f"  {output}")
