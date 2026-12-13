"""Shared plotting style and data helpers for thesis figures."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap


BLUE = "#2F5597"
LIGHT_BLUE = "#D9EAF7"
DEEP_BLUE = "#1D4ED8"
ORANGE = "#F28E2B"
GRAY = "#BFBFBF"
DARK_GRAY = "#4D4D4D"
TEXT = "#1F2937"
GRID = "#E2E8F0"
LAND = "#F8FAFC"
WATER = "#EAF3F8"

POI_CATEGORIES = [
    ("poi_commercial", "商业服务", BLUE),
    ("poi_residential", "居住生活", "#10B981"),
    ("poi_transport", "交通设施", "#64748B"),
    ("poi_public", "公共服务", "#8B5CF6"),
    ("poi_industry", "产业办公", "#475569"),
    ("poi_charging", "充电供给", ORANGE),
]


def configure_matplotlib() -> None:
    plt.rcParams.update(
        {
            "font.family": ["Times New Roman", "FangSong", "SimSun"],
            "font.serif": ["Times New Roman", "FangSong", "SimSun"],
            "font.sans-serif": ["FangSong", "SimSun", "Times New Roman"],
            "axes.unicode_minus": False,
            "font.size": 10.5,
            "axes.labelsize": 10.5,
            "axes.titlesize": 10.5,
            "xtick.labelsize": 10.5,
            "ytick.labelsize": 10.5,
            "legend.fontsize": 10.5,
            "figure.dpi": 300,
            "savefig.dpi": 300,
            "axes.linewidth": 0.5,
            "axes.edgecolor": "#94A3B8",
            "axes.labelcolor": TEXT,
            "xtick.color": "#475569",
            "ytick.color": "#475569",
            "xtick.direction": "in",
            "ytick.direction": "in",
            "xtick.major.width": 0.5,
            "ytick.major.width": 0.5,
            "xtick.minor.width": 0.5,
            "ytick.minor.width": 0.5,
            "grid.color": GRID,
            "grid.linewidth": 0.5,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "svg.fonttype": "none",
        }
    )


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def safe_float(row: dict[str, str] | None, key: str, default: float = 0.0) -> float:
    if not row:
        return default
    try:
        value = row.get(key, "")
        return default if value == "" else float(value)
    except (TypeError, ValueError):
        return default


def safe_int(row: dict[str, str] | None, key: str, default: int = 0) -> int:
    return int(round(safe_float(row, key, float(default))))


def thesis_cmap(name: str = "thesis_blue") -> LinearSegmentedColormap:
    if name == "blue_orange":
        colors = ["#EFF6FF", "#93C5FD", BLUE, ORANGE]
    else:
        colors = ["#EFF6FF", "#BFDBFE", "#60A5FA", DEEP_BLUE]
    return LinearSegmentedColormap.from_list(name, colors)


def save_figure(fig, path_without_suffix: Path, formats: tuple[str, ...] = ("pdf", "svg", "png")) -> None:
    path_without_suffix.parent.mkdir(parents=True, exist_ok=True)
    for suffix in formats:
        fig.savefig(path_without_suffix.with_suffix(f".{suffix}"))


def convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    unique = sorted(set(points))
    if len(unique) <= 1:
        return unique

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for point in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)

    upper: list[tuple[float, float]] = []
    for point in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)

    return lower[:-1] + upper[:-1]


def draw_spatial_context(ax, lons: list[float], lats: list[float]) -> None:
    lon_min, lon_max = min(lons), max(lons)
    lat_min, lat_max = min(lats), max(lats)
    lon_pad = max((lon_max - lon_min) * 0.06, 0.01)
    lat_pad = max((lat_max - lat_min) * 0.06, 0.01)
    ax.set_xlim(lon_min - lon_pad, lon_max + lon_pad)
    ax.set_ylim(lat_min - lat_pad, lat_max + lat_pad)
    ax.set_facecolor(LAND)
    ax.grid(True, zorder=0)
    ax.set_xlabel("经度")
    ax.set_ylabel("纬度")
    ax.set_aspect(1.0 / math.cos(math.radians((lat_min + lat_max) / 2)))

    hull = convex_hull(list(zip(lons, lats)))
    if len(hull) >= 3:
        xs, ys = zip(*(hull + [hull[0]]))
        ax.fill(xs, ys, color=WATER, alpha=0.45, zorder=0)
        ax.plot(xs, ys, color="#CBD5E1", linewidth=0.5, zorder=1)

    ax.text(
        0.01,
        0.01,
        "底图：候选点经纬度外包络与坐标参考网",
        transform=ax.transAxes,
        fontsize=10.5,
        color="#64748B",
        ha="left",
        va="bottom",
    )


def annotation_offset(index: int, total: int) -> tuple[float, float]:
    angles = [35, -35, 75, -75, 145, -145, 0, 180]
    radius = 13 + 3 * (index % 3)
    angle = math.radians(angles[index % len(angles)] + (index // len(angles)) * 18)
    return radius * math.cos(angle), radius * math.sin(angle)
