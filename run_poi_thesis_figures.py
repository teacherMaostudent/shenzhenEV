#!/usr/bin/env python
"""Generate the official POI figures used by the thesis PDF.

The plotting implementation lives in ``urbanev_stwma.publication_figures`` so
all POI charts share one style, one data loader and one output policy.
"""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from urbanev_stwma.publication_figures import generate_poi_figures


if __name__ == "__main__":
    outputs = generate_poi_figures(ROOT / "figures" / "poi")
    print("Generated POI thesis figures:")
    for output in outputs:
        print(f"  {output}")
