#!/usr/bin/env python
"""Standalone Amap POI data collection for UrbanEV candidate sites.

Usage:
    python run_amap_poi.py --candidates outputs/intermediate/08_candidate_sites_and_constraints.csv \\
                           --api-key YOUR_AMAP_KEY \\
                           --radii 500,1000 \\
                           --output outputs/intermediate/08b_amap_poi_features.csv

This script can be run independently or before the main pipeline to pre-collect
POI data. The cached API responses survive pipeline re-runs.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import List

# Allow running from the project root without installing the package.
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from src.urbanev_stwma.amap_poi import (
    POIFeatures,
    collect_candidate_pois,
    read_poi_features_csv,
    write_poi_features_csv,
)


class _Candidate:
    """Minimal candidate stub for the POI collector."""

    __slots__ = ("site_id", "lat", "lon")

    def __init__(self, site_id: int, lat: float, lon: float) -> None:
        self.site_id = site_id
        self.lat = lat
        self.lon = lon


def load_candidates(path: str) -> List[_Candidate]:
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Candidate file not found: {target}")
    with target.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    candidates: List[_Candidate] = []
    for row in rows:
        sid = int(row.get("site_id", 0))
        lat = float(row.get("lat", 0))
        lon = float(row.get("lon", 0))
        candidates.append(_Candidate(sid, lat, lon))
    return candidates


def print_progress(current: int, total: int) -> None:
    pct = current / total * 100 if total else 0
    print(f"\r  POI collection: {current}/{total} ({pct:.1f}%)", end="", flush=True)
    if current >= total:
        print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect Amap POI features for UrbanEV candidate sites",
    )
    parser.add_argument(
        "--candidates",
        required=True,
        help="Path to candidate sites CSV (08_candidate_sites_and_constraints.csv)",
    )
    parser.add_argument(
        "--api-key",
        required=True,
        help="Amap Web-service API key (from https://console.amap.com/)",
    )
    parser.add_argument(
        "--radii",
        default="1000",
        help="Comma-separated search radii in metres (default: 1000)",
    )
    parser.add_argument(
        "--output",
        default="outputs/intermediate/08b_amap_poi_features.csv",
        help="Output CSV path for POI features",
    )
    parser.add_argument(
        "--cache-dir",
        default="amap_poi_cache",
        help="Directory for caching per-location API responses",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.15,
        help="Delay between API calls in seconds (default: 0.15)",
    )
    parser.add_argument(
        "--from-cache",
        default=None,
        help="Skip API calls and use previously collected POI features CSV",
    )
    args = parser.parse_args()

    # Fast path: load from previously collected CSV
    if args.from_cache:
        print(f"Loading POI features from cache: {args.from_cache}")
        features = read_poi_features_csv(args.from_cache)
        if not features:
            print("  No features found in cache file.", file=sys.stderr)
            sys.exit(1)
        print(f"  Loaded {len(features)} POI feature records.")
        write_poi_features_csv(features, args.output)
        print(f"  Written to: {args.output}")
        return

    # Normal path: collect from API
    radii = [int(r.strip()) for r in args.radii.split(",") if r.strip()]
    if not radii:
        print("Error: at least one radius is required.", file=sys.stderr)
        sys.exit(1)

    print(f"Loading candidates from: {args.candidates}")
    candidates = load_candidates(args.candidates)
    print(f"  Found {len(candidates)} candidate sites.")

    total_ops = len(candidates) * len(radii)
    print(f"Radii: {radii} m")
    print(f"Total API operations (cached responses excluded): up to {total_ops}")
    print(f"Cache directory: {args.cache_dir}")
    print(f"API delay: {args.delay} s")
    print()

    features = collect_candidate_pois(
        candidates,
        radii=radii,
        api_key=args.api_key,
        cache_dir=args.cache_dir,
        delay_seconds=args.delay,
        progress_callback=print_progress,
    )

    print(f"\nCollected {len(features)} POI feature records.")

    if features:
        write_poi_features_csv(features, args.output)
        print(f"Written to: {args.output}")

        # Summary statistics
        total_pois = sum(f.poi_total for f in features)
        by_category = {
            "商业服务": sum(f.poi_commercial for f in features),
            "居住生活": sum(f.poi_residential for f in features),
            "交通设施": sum(f.poi_transport for f in features),
            "公共服务": sum(f.poi_public for f in features),
            "产业办公": sum(f.poi_industry for f in features),
            "充电供给": sum(f.poi_charging for f in features),
            "停车设施": sum(f.poi_parking for f in features),
        }
        n = len(features)
        print(f"\nSummary (across {n} feature records, radius={radii}):")
        print(f"  Total POIs collected: {total_pois}")
        print(f"  Average POIs per site: {total_pois / n:.1f}")
        for label, count in by_category.items():
            print(f"  {label}: {count} ({count / max(1, total_pois) * 100:.1f}%)")
    else:
        print("Warning: No POI features were collected. Check API key and network.",
              file=sys.stderr)


if __name__ == "__main__":
    main()
