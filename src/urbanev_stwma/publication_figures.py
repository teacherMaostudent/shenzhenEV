"""Publication-quality figure generation for UrbanEV-STWMA."""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

from .plot_style import (
    BLUE,
    DARK_GRAY,
    DEEP_BLUE,
    GRAY,
    GRID,
    ORANGE,
    POI_CATEGORIES,
    annotation_offset,
    configure_matplotlib,
    draw_spatial_context,
    read_csv,
    safe_float,
    safe_int,
    save_figure,
    thesis_cmap,
)


ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "outputs_full_system" / "intermediate"
REPORT_DIR = ROOT / "outputs_full_system"


def _load_rows() -> list[dict[str, object]]:
    candidates = read_csv(DATA_DIR / "08_candidate_sites_and_constraints.csv")
    poi_rows = read_csv(DATA_DIR / "08b_amap_poi_features.csv")
    recommended = read_csv(REPORT_DIR / "recommended_sites.csv")
    poi_by_id = {safe_int(row, "candidate_id"): row for row in poi_rows}
    rec_ids = {safe_int(row, "site_id") for row in recommended}

    rows: list[dict[str, object]] = []
    for candidate in candidates:
        site_id = safe_int(candidate, "site_id")
        poi = poi_by_id.get(site_id)
        item: dict[str, object] = {
            "site_id": site_id,
            "zone_id": safe_int(candidate, "zone_id"),
            "lon": safe_float(candidate, "lon"),
            "lat": safe_float(candidate, "lat"),
            "source": candidate.get("source", ""),
            "is_recommended": site_id in rec_ids,
            "has_poi": poi is not None,
            "poi_total": safe_int(poi, "poi_total"),
            "poi_mix_index": safe_float(poi, "poi_mix_index"),
        }
        for key, _, _ in POI_CATEGORIES:
            item[key] = safe_int(poi, key)
        item["poi_transport_parking"] = safe_int(poi, "poi_transport") + safe_int(poi, "poi_parking")
        rows.append(item)
    return rows


def _metric_max(rows: list[dict[str, object]], key: str) -> float:
    return max(float(row[key]) for row in rows) or 1.0


def _has_poi(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    return [row for row in rows if row["has_poi"]]


def figure_category_distribution(rows: list[dict[str, object]], out_dir: Path) -> None:
    poi_rows = _has_poi(rows)
    totals = [sum(float(row[key]) for row in poi_rows) for key, _, _ in POI_CATEGORIES]
    labels = [label for _, label, _ in POI_CATEGORIES]
    colors = [color for _, _, color in POI_CATEGORIES]
    grand_total = sum(totals) or 1.0

    fig, ax = plt.subplots(figsize=(7.6, 4.6), constrained_layout=True)
    y = np.arange(len(labels))
    ax.barh(y, totals, color=colors, height=0.56)
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_xlim(3, max(totals) * 1.65)
    ax.set_xlabel("POI 数量/个（对数坐标）")
    ax.set_title("候选站点 1000 m 半径 POI 类别构成", loc="left")
    ax.grid(axis="x")
    ax.set_axisbelow(True)
    for index, value in enumerate(totals):
        percent = value / grand_total * 100
        ax.text(value * 1.12, index, f"{value:,.0f}（{percent:.1f}%）", va="center", fontsize=10.5)
    ax.text(
        0.0,
        -0.14,
        "注：横轴采用对数坐标，以同时呈现商业服务主导和小类 POI 的数量差异。",
        transform=ax.transAxes,
        fontsize=10.5,
        color=DARK_GRAY,
        va="top",
    )
    save_figure(fig, out_dir / "fig_poi_category_distribution")
    plt.close(fig)


def figure_recommended_vs_others(rows: list[dict[str, object]], out_dir: Path) -> None:
    poi_rows = _has_poi(rows)
    rec = [row for row in poi_rows if row["is_recommended"]]
    other = [row for row in poi_rows if not row["is_recommended"]]
    metrics = [
        ("商业活跃度", "poi_commercial"),
        ("居住服务", "poi_residential"),
        ("交通可达性", "poi_transport"),
        ("公共服务", "poi_public"),
        ("产业办公", "poi_industry"),
        ("功能混合度", "poi_mix_index"),
    ]
    rec_vals = []
    other_vals = []
    for _, key in metrics:
        max_value = _metric_max(poi_rows, key)
        rec_vals.append(np.mean([float(row[key]) / max_value for row in rec]) if rec else 0.0)
        other_vals.append(np.mean([float(row[key]) / max_value for row in other]) if other else 0.0)

    labels = [label for label, _ in metrics]
    y = np.arange(len(labels))
    fig, ax = plt.subplots(figsize=(7.4, 4.8), constrained_layout=True)
    ax.barh(y - 0.18, rec_vals, height=0.34, color=DEEP_BLUE, label="推荐站点")
    ax.barh(y + 0.18, other_vals, height=0.34, color="#94A3B8", label="未推荐候选点")
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 1.0)
    ax.set_xlabel("归一化均值")
    ax.set_title("推荐站点与未推荐候选点的 POI 指标均值比较", loc="left")
    ax.grid(axis="x")
    ax.legend(frameon=False, loc="lower right")
    for index, value in enumerate(rec_vals):
        ax.text(value + 0.015, index - 0.18, f"{value:.2f}", va="center", fontsize=10.5)
    for index, value in enumerate(other_vals):
        ax.text(value + 0.015, index + 0.18, f"{value:.2f}", va="center", fontsize=10.5, color=DARK_GRAY)
    save_figure(fig, out_dir / "fig_poi_recommended_vs_others")
    plt.close(fig)


def figure_mix_distribution(rows: list[dict[str, object]], out_dir: Path) -> None:
    vals = np.array([float(row["poi_mix_index"]) for row in _has_poi(rows)])
    fig, ax = plt.subplots(figsize=(7.2, 4.3), constrained_layout=True)
    ax.hist(vals, bins=12, color="#60A5FA", edgecolor="white", linewidth=0.5)
    ax.axvline(float(vals.mean()), color=ORANGE, linewidth=0.5, label=f"均值 {vals.mean():.3f}")
    ax.set_xlabel("功能混合指数")
    ax.set_ylabel("候选点数量/个")
    ax.set_title("候选站点 POI 功能混合度分布", loc="left")
    ax.grid(axis="y")
    ax.legend(frameon=False)
    save_figure(fig, out_dir / "fig_poi_mix_distribution")
    plt.close(fig)


def figure_spatial_distribution(rows: list[dict[str, object]], out_dir: Path) -> None:
    lons = [float(row["lon"]) for row in rows]
    lats = [float(row["lat"]) for row in rows]
    poi_rows = _has_poi(rows)
    non_rec = [row for row in poi_rows if not row["is_recommended"]]
    rec = [row for row in rows if row["is_recommended"]]
    max_commercial = _metric_max(poi_rows, "poi_commercial")
    cmap = thesis_cmap()

    fig, ax = plt.subplots(figsize=(7.4, 5.6), constrained_layout=True)
    draw_spatial_context(ax, lons, lats)
    sc = ax.scatter(
        [float(row["lon"]) for row in non_rec],
        [float(row["lat"]) for row in non_rec],
        c=[float(row["poi_commercial"]) / max_commercial for row in non_rec],
        s=[12 + np.sqrt(float(row["poi_total"])) * 1.9 for row in non_rec],
        cmap=cmap,
        vmin=0,
        vmax=1,
        alpha=0.54,
        edgecolors="none",
        zorder=2,
    )
    ax.scatter(
        [float(row["lon"]) for row in rec],
        [float(row["lat"]) for row in rec],
        s=88,
        facecolors="none",
        edgecolors=ORANGE,
        linewidths=1.8,
        zorder=4,
        label="推荐站点",
    )
    for index, row in enumerate(rec):
        dx, dy = annotation_offset(index, len(rec))
        ax.annotate(
            f"C{int(row['site_id']):03d}",
            xy=(float(row["lon"]), float(row["lat"])),
            xytext=(dx, dy),
            textcoords="offset points",
            ha="center",
            va="center",
            fontsize=10.5,
            color="#9A3412",
            bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": ORANGE, "lw": 0.7, "alpha": 0.9},
            arrowprops={"arrowstyle": "-", "color": ORANGE, "lw": 0.45, "shrinkA": 2, "shrinkB": 4},
            zorder=5,
        )
    cbar = fig.colorbar(sc, ax=ax, shrink=0.78, pad=0.018)
    cbar.set_label("商业 POI 强度（归一化）")
    ax.set_title("候选站点商业 POI 强度与推荐站点空间分布", loc="left")
    ax.legend(frameon=False, loc="upper right")
    save_figure(fig, out_dir / "fig_poi_spatial_distribution")
    plt.close(fig)


def figure_site_profile_heatmap(rows: list[dict[str, object]], out_dir: Path) -> None:
    rec = sorted([row for row in rows if row["is_recommended"]], key=lambda row: int(row["site_id"]))
    keys = [key for key, _, _ in POI_CATEGORIES]
    labels = [label for _, label, _ in POI_CATEGORIES]
    maxima = [_metric_max(rows, key) for key in keys]
    matrix = np.array([[float(row[key]) / maxima[index] if row["has_poi"] else np.nan for index, key in enumerate(keys)] for row in rec])

    cmap = thesis_cmap().copy()
    cmap.set_bad("#E5E7EB")
    fig, ax = plt.subplots(figsize=(7.8, 5.8), constrained_layout=True)
    image = ax.imshow(matrix, aspect="auto", cmap=cmap, vmin=0, vmax=1)
    ax.set_xticks(np.arange(len(labels)), labels)
    ax.set_yticks(np.arange(len(rec)), [f"C{int(row['site_id']):03d}" for row in rec])
    ax.set_title("最终推荐站点 POI 功能画像热力图", loc="left")
    ax.tick_params(axis="x", labelrotation=0)
    ax.set_xticks(np.arange(-0.5, len(labels), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(rec), 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=0.5)
    ax.tick_params(which="minor", bottom=False, left=False)
    for row_index, row in enumerate(rec):
        if not row["has_poi"]:
            ax.text(
                (len(keys) - 1) / 2,
                row_index,
                "无 POI 数据",
                ha="center",
                va="center",
                fontsize=10.5,
                color=DARK_GRAY,
                bbox={"boxstyle": "round,pad=0.18", "fc": "#F8FAFC", "ec": "#CBD5E1", "lw": 0.6},
            )
            continue
        for col_index, key in enumerate(keys):
            value = int(row[key])
            normalized = matrix[row_index, col_index]
            color = "white" if normalized >= 0.72 else "#111827"
            ax.text(col_index, row_index, f"{value}", ha="center", va="center", fontsize=10.5, color=color)
    cbar = fig.colorbar(image, ax=ax, shrink=0.82, pad=0.018)
    cbar.set_label("归一化强度")
    save_figure(fig, out_dir / "fig_poi_site_profile_heatmap")
    plt.close(fig)


def figure_poi_scatter(rows: list[dict[str, object]], out_dir: Path, prefix: str = "fig_urbanev_poi_scatter") -> None:
    poi_rows = _has_poi(rows)
    rec = [row for row in poi_rows if row["is_recommended"]]
    other = [row for row in poi_rows if not row["is_recommended"]]

    fig, ax = plt.subplots(figsize=(6.6, 5.2), constrained_layout=True)
    hb = ax.hexbin(
        [float(row["poi_commercial"]) for row in other],
        [float(row["poi_transport_parking"]) for row in other],
        gridsize=24,
        cmap=thesis_cmap(),
        mincnt=1,
        linewidths=0,
        alpha=0.72,
    )
    ax.scatter(
        [float(row["poi_commercial"]) for row in rec],
        [float(row["poi_transport_parking"]) for row in rec],
        s=58,
        marker="D",
        color=ORANGE,
        edgecolors="#9A3412",
        linewidths=0.7,
        label="推荐站点",
        zorder=3,
    )
    for index, row in enumerate(rec):
        dx, dy = annotation_offset(index, len(rec))
        ax.annotate(f"S{int(row['site_id'])}", (float(row["poi_commercial"]), float(row["poi_transport_parking"])), xytext=(dx, dy), textcoords="offset points", fontsize=10.5, ha="center", va="center")
    ax.set_xlabel("商业服务 POI 数量/个")
    ax.set_ylabel("交通与停车 POI 数量/个")
    ax.set_title("商业服务与交通可达性下的推荐站点分布", loc="left")
    ax.grid(True)
    fig.colorbar(hb, ax=ax, shrink=0.78, pad=0.018, label="候选点密度")
    ax.legend(frameon=False)
    save_figure(fig, out_dir / prefix)
    plt.close(fig)


def generate_poi_figures(out_dir: Path | None = None) -> list[Path]:
    configure_matplotlib()
    target = out_dir or (ROOT / "figures" / "poi")
    rows = _load_rows()
    figure_category_distribution(rows, target)
    figure_recommended_vs_others(rows, target)
    figure_mix_distribution(rows, target)
    figure_spatial_distribution(rows, target)
    figure_site_profile_heatmap(rows, target)
    return sorted(target.glob("fig_poi_*.*"))


def generate_map_compat_figures(out_dir: Path | None = None) -> list[Path]:
    configure_matplotlib()
    target = out_dir or (ROOT / "outputs_full_system" / "figures")
    rows = _load_rows()
    figure_spatial_distribution(rows, target)
    for suffix in ("pdf", "svg", "png"):
        source = target / f"fig_poi_spatial_distribution.{suffix}"
        if source.exists():
            source.replace(target / f"fig-urbanev-poi-density.{suffix}")
    figure_poi_scatter(rows, target, "fig-urbanev-poi-scatter")
    figure_category_distribution(rows, target)
    for suffix in ("pdf", "svg", "png"):
        source = target / f"fig_poi_category_distribution.{suffix}"
        if source.exists():
            source.replace(target / f"fig-urbanev-poi-composition.{suffix}")
    figure_spatial_distribution(rows, target)
    for suffix in ("pdf", "svg", "png"):
        source = target / f"fig_poi_spatial_distribution.{suffix}"
        if source.exists():
            source.replace(target / f"fig-urbanev-poi-recommended.{suffix}")
    return sorted(target.glob("fig-urbanev-poi-*.*"))


def generate_all() -> None:
    poi_outputs = generate_poi_figures()
    map_outputs = generate_map_compat_figures()
    print("Generated publication figures:")
    for path in poi_outputs + map_outputs:
        print(f"  {path}")
