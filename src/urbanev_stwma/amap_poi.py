"""Amap (高德) POI API integration for UrbanEV candidate site evaluation.

Provides real POI data collection around candidate charging station sites,
replacing proxy-based POI indicators with actual urban function data.

Usage:
    from urbanev_stwma.amap_poi import collect_candidate_pois, POIFeatures

    features = collect_candidate_pois(candidates, radii=[1000], api_key="your_key")
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import urllib.error
import urllib.request

# ── Amap POI typecode → thesis category mapping ──────────────────────────
# Classification strategy: match first 4 digits, fall back to first 2 digits.
AMAP_TYPECODE_TO_CATEGORY: Dict[str, str] = {
    # ── 4-digit (medium-category) keys ──
    # 商业服务 (Commercial service) — dining, shopping, life services, lodging
    "0500": "commercial",
    "0600": "commercial",
    "0700": "commercial",
    "1000": "commercial",
    "1100": "commercial",  # scenic spots → tourism commercial
    "1600": "commercial",  # finance/insurance
    # 居住生活 (Residential)
    "1201": "residential",  # 住宅小区
    "1200": "residential",  # 商务住宅 (broad)
    # 交通设施 (Transport)
    "1500": "transport",
    "1900": "transport",
    # 公共服务 (Public service)
    "0900": "public",
    "1300": "public",
    "1400": "public",
    "1800": "public",
    # 产业办公 (Industry / office)
    "1700": "industry",
    "1202": "industry",  # 商务写字楼
    "1203": "industry",  # 产业园
    # 充电供给 (Charging supply)
    "1512": "charging",  # 充电站
    "0100": "charging",  # 汽车服务
    "1509": "charging",  # 停车场 → also charging-related

    # ── 2-digit (big-category) fallback keys ──
    "05": "commercial",
    "06": "commercial",
    "07": "commercial",
    "10": "commercial",
    "11": "commercial",
    "16": "commercial",
    "12": "residential",
    "15": "transport",
    "19": "transport",
    "09": "public",
    "13": "public",
    "14": "public",
    "18": "public",
    "17": "industry",
    "01": "charging",
}

PARKING_TYPECODE_PREFIXES = {"1509"}

CATEGORY_ORDER = ["commercial", "residential", "transport", "public", "industry", "charging"]


def classify_poi(typecode: str) -> str:
    """Classify an Amap POI typecode into a thesis category.

    Returns one of: commercial, residential, transport, public, industry, charging, other.
    """
    tc = typecode.strip()
    if len(tc) >= 4 and tc[:4] in AMAP_TYPECODE_TO_CATEGORY:
        return AMAP_TYPECODE_TO_CATEGORY[tc[:4]]
    if tc[:2] in AMAP_TYPECODE_TO_CATEGORY:
        return AMAP_TYPECODE_TO_CATEGORY[tc[:2]]
    return "other"


def is_parking_poi(typecode: str) -> bool:
    return typecode.strip()[:4] in PARKING_TYPECODE_PREFIXES


# ── Output dataclass ──────────────────────────────────────────────────────


@dataclass
class POIFeatures:
    candidate_id: int
    lon: float
    lat: float
    radius: int
    poi_total: int = 0
    poi_commercial: int = 0
    poi_residential: int = 0
    poi_transport: int = 0
    poi_public: int = 0
    poi_industry: int = 0
    poi_charging: int = 0
    poi_parking: int = 0
    poi_entropy: float = 0.0
    poi_mix_index: float = 0.0

    @property
    def fieldnames(self) -> List[str]:
        return [
            "candidate_id",
            "lon",
            "lat",
            "radius",
            "poi_total",
            "poi_commercial",
            "poi_residential",
            "poi_transport",
            "poi_public",
            "poi_industry",
            "poi_charging",
            "poi_parking",
            "poi_entropy",
            "poi_mix_index",
        ]

    def as_dict(self) -> Dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "lon": round(self.lon, 6),
            "lat": round(self.lat, 6),
            "radius": self.radius,
            "poi_total": self.poi_total,
            "poi_commercial": self.poi_commercial,
            "poi_residential": self.poi_residential,
            "poi_transport": self.poi_transport,
            "poi_public": self.poi_public,
            "poi_industry": self.poi_industry,
            "poi_charging": self.poi_charging,
            "poi_parking": self.poi_parking,
            "poi_entropy": round(self.poi_entropy, 4),
            "poi_mix_index": round(self.poi_mix_index, 4),
        }

    @staticmethod
    def from_row(row: Dict[str, str]) -> "POIFeatures":
        return POIFeatures(
            candidate_id=int(row.get("candidate_id", 0)),
            lon=float(row.get("lon", 0)),
            lat=float(row.get("lat", 0)),
            radius=int(row.get("radius", 0)),
            poi_total=int(row.get("poi_total", 0)),
            poi_commercial=int(row.get("poi_commercial", 0)),
            poi_residential=int(row.get("poi_residential", 0)),
            poi_transport=int(row.get("poi_transport", 0)),
            poi_public=int(row.get("poi_public", 0)),
            poi_industry=int(row.get("poi_industry", 0)),
            poi_charging=int(row.get("poi_charging", 0)),
            poi_parking=int(row.get("poi_parking", 0)),
            poi_entropy=float(row.get("poi_entropy", 0)),
            poi_mix_index=float(row.get("poi_mix_index", 0)),
        )


# ── Amap API client ───────────────────────────────────────────────────────


def _fetch_around(
    location: str,
    radius: int,
    api_key: str,
    types: str = "",
    page: int = 1,
    timeout: int = 15,
) -> dict:
    """Call Amap around-search API. Returns parsed JSON dict."""
    params = {
        "key": api_key,
        "location": location,
        "radius": str(radius),
        "offset": "25",
        "page": str(page),
        "extensions": "all",
    }
    if types:
        params["types"] = types
    qs = "&".join(f"{k}={urllib.request.quote(str(v))}" for k, v in params.items())
    url = f"https://restapi.amap.com/v3/place/around?{qs}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError) as exc:
        return {"status": "0", "info": str(exc)}


# ── Per-site collection ───────────────────────────────────────────────────


def _collect_one_site(
    site_id: int,
    lat: float,
    lon: float,
    radius: int,
    api_key: str,
    cache_path: Path,
    delay_seconds: float,
) -> Optional[POIFeatures]:
    location = f"{lon:.6f},{lat:.6f}"
    cache_key = hashlib.md5(f"{location}_{radius}".encode()).hexdigest()
    cache_file = cache_path / f"{cache_key}.json"

    all_pois: List[dict] = []
    if cache_file.exists():
        try:
            all_pois = json.loads(cache_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            cache_file.unlink(missing_ok=True)

    if not all_pois:
        page = 1
        while page <= 20:  # safety cap
            data = _fetch_around(location, radius, api_key, page=page)
            if data.get("status") != "1":
                break
            pois = data.get("pois") or []
            if not pois:
                break
            all_pois.extend(pois)
            total = int(data.get("count", "0"))
            if len(all_pois) >= total:
                break
            page += 1
            if page > 1:
                time.sleep(delay_seconds)

        if all_pois:
            cache_file.write_text(
                json.dumps(all_pois, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        # Small delay between distinct site calls (only when hitting the API)
        time.sleep(delay_seconds)

    if not all_pois:
        return None

    counts: Dict[str, int] = {cat: 0 for cat in CATEGORY_ORDER}
    counts["parking"] = 0

    for poi in all_pois:
        tc = poi.get("typecode", "")
        cat = classify_poi(tc)
        if cat in counts:
            counts[cat] += 1
        if is_parking_poi(tc):
            counts["parking"] += 1

    total = len(all_pois)
    category_counts = [counts[c] for c in CATEGORY_ORDER]
    entropy = _shannon_entropy(category_counts)
    n_cats = len(CATEGORY_ORDER)
    mix_index = entropy / math.log(n_cats) if entropy > 0 and n_cats > 1 else 0.0

    return POIFeatures(
        candidate_id=site_id,
        lon=lon,
        lat=lat,
        radius=radius,
        poi_total=total,
        poi_commercial=counts["commercial"],
        poi_residential=counts["residential"],
        poi_transport=counts["transport"],
        poi_public=counts["public"],
        poi_industry=counts["industry"],
        poi_charging=counts["charging"],
        poi_parking=counts["parking"],
        poi_entropy=round(entropy, 4),
        poi_mix_index=round(mix_index, 4),
    )


def _shannon_entropy(counts: List[int]) -> float:
    total = sum(counts)
    if total <= 0:
        return 0.0
    ent = 0.0
    for c in counts:
        if c > 0:
            p = c / total
            ent -= p * math.log(p)
    return ent


# ── Public API ────────────────────────────────────────────────────────────


def collect_candidate_pois(
    candidates: list,
    radii: List[int],
    api_key: str,
    cache_dir: str | Path = "amap_poi_cache",
    delay_seconds: float = 0.15,
    progress_callback=None,
) -> List[POIFeatures]:
    """Collect POI features for all candidate sites at given radii.

    Args:
        candidates: Sequence of objects with ``site_id``, ``lat``, ``lon`` attributes.
        radii: Radii in metres, e.g. ``[500, 1000]``.
        api_key: Amap Web-service API key (not JS API key).
        cache_dir: Directory for API response cache (per-location JSON).
        delay_seconds: Inter-call delay to respect API rate limits.
        progress_callback: Optional callable(current, total) for progress reporting.

    Returns:
        List of ``POIFeatures``, one per (candidate, radius) combination.
    """
    cache_path = Path(cache_dir)
    cache_path.mkdir(parents=True, exist_ok=True)

    total_ops = len(candidates) * len(radii)
    results: List[POIFeatures] = []
    completed = 0

    for candidate in candidates:
        for radius in radii:
            features = _collect_one_site(
                candidate.site_id,
                candidate.lat,
                candidate.lon,
                radius,
                api_key,
                cache_path,
                delay_seconds,
            )
            if features is not None:
                results.append(features)
            completed += 1
            if progress_callback:
                progress_callback(completed, total_ops)

    return results


def write_poi_features_csv(features: List[POIFeatures], path: str | Path) -> None:
    """Write POI features to a CSV file that can be merged with candidate data."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not features:
        target.write_text("", encoding="utf-8-sig")
        return
    with target.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=features[0].fieldnames)
        writer.writeheader()
        for feat in features:
            writer.writerow(feat.as_dict())


def read_poi_features_csv(path: str | Path) -> List[POIFeatures]:
    """Read POI features from a previously written CSV."""
    target = Path(path)
    if not target.exists():
        return []
    with target.open("r", encoding="utf-8-sig", newline="") as f:
        return [POIFeatures.from_row(row) for row in csv.DictReader(f)]


def build_poi_index(
    features: List[POIFeatures],
    radius: int = 1000,
) -> Dict[int, POIFeatures]:
    """Build a candidate_id → POIFeatures lookup for a specific radius."""
    return {
        f.candidate_id: f
        for f in features
        if f.radius == radius
    }


def derive_poi_indicators(features: List[POIFeatures]) -> List[Dict[str, object]]:
    """Derive the five core POI indicators (document section 4) from raw features.

    Returns a list of dicts with keys:
        candidate_id, business_activity, residential_service,
        transport_accessibility, supply_saturation, function_mix
    """
    if not features:
        return []

    # Normalisation ranges
    commercial_vals = [f.poi_commercial for f in features]
    residential_vals = [f.poi_residential for f in features]
    transport_vals = [f.poi_transport + f.poi_parking for f in features]
    charging_vals = [f.poi_charging for f in features]
    total_vals = [f.poi_total for f in features]

    def _minmax(val: float, vals: List[float]) -> float:
        lo, hi = min(vals), max(vals)
        if abs(hi - lo) < 1e-9:
            return 0.5
        return (val - lo) / (hi - lo)

    indicators = []
    for f in features:
        business = _minmax(f.poi_commercial, commercial_vals)
        residential = _minmax(f.poi_residential, residential_vals)
        transport = _minmax(f.poi_transport + f.poi_parking, transport_vals)
        saturation = _minmax(f.poi_charging, charging_vals)
        density = _minmax(f.poi_total, total_vals)

        indicators.append({
            "candidate_id": f.candidate_id,
            "radius": f.radius,
            "business_activity": round(business, 4),
            "residential_service": round(residential, 4),
            "transport_accessibility": round(transport, 4),
            "supply_saturation": round(saturation, 4),
            "poi_density": round(density, 4),
            "function_mix": f.poi_mix_index,
            "function_mix_entropy": f.poi_entropy,
        })

    return indicators


def aggregate_poi_for_plan(
    selected_site_ids: List[int],
    poi_index: Dict[int, "POIFeatures"],
) -> Dict[str, float]:
    """Aggregate POI features across the selected sites of a single plan.

    Returns a dict with keys suitable for TOPSIS decision matrix columns:
        poi_business, poi_transport, poi_saturation, poi_mix
    """
    if not selected_site_ids or not poi_index:
        return {"poi_business": 0.0, "poi_transport": 0.0, "poi_saturation": 0.0, "poi_mix": 0.0}

    features = [poi_index[sid] for sid in selected_site_ids if sid in poi_index]
    if not features:
        return {"poi_business": 0.0, "poi_transport": 0.0, "poi_saturation": 0.0, "poi_mix": 0.0}

    n = len(features)
    business = sum(f.poi_commercial for f in features) / n
    transport = sum(f.poi_transport + f.poi_parking for f in features) / n
    saturation = sum(f.poi_charging for f in features) / n
    mix = sum(f.poi_mix_index for f in features) / n

    return {
        "poi_business": round(business, 3),
        "poi_transport": round(transport, 3),
        "poi_saturation": round(saturation, 3),
        "poi_mix": round(mix, 4),
    }
