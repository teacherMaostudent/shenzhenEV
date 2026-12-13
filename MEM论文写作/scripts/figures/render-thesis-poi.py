"""Refresh or check the inline POI figure data with Python -I, using only the stdlib."""

from argparse import ArgumentParser
from collections import Counter
import csv
from decimal import Decimal
import json
from math import cos, radians
from pathlib import Path
from statistics import mean, pstdev


ROOT = Path(__file__).resolve().parents[2]
PATHS = json.loads((ROOT / "project-paths.json").read_text(encoding="utf-8-sig"))
FIGURES = (ROOT / PATHS["legacyFigures"] / "poi").resolve()
RUN_ID = "20260527T065239Z"
CATEGORIES = (
    "poi_commercial",
    "poi_industry",
    "poi_residential",
    "poi_public",
    "poi_charging",
    "poi_transport",
)
COMPARISON = ("poi_total", *CATEGORIES[:4], "poi_transport", "poi_mix_index")
BEGIN = "% BEGIN ARCHIVE DATA\n"
END = "% END ARCHIVE DATA"


def index_csv(path, key):
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = {}
        for row in csv.DictReader(source):
            site = int(row[key])
            if site in rows:
                raise ValueError(f"Duplicate candidate {site} in {path}")
            rows[site] = row
    return rows


def load_archive(archive):
    manifest = json.loads((archive / "full_system_execution_manifest.json").read_text(encoding="utf-8-sig"))
    if manifest["run_id"] != RUN_ID:
        raise ValueError(f"Expected archived run {RUN_ID}, got {manifest['run_id']}")

    intermediate = archive / "intermediate"
    candidates = index_csv(intermediate / "08_candidate_sites_and_constraints.csv", "site_id")
    features = index_csv(intermediate / "08b_amap_poi_features.csv", "candidate_id")
    recommendations = index_csv(archive / "recommended_sites.csv", "site_id")
    for source in (features, recommendations):
        for site, row in source.items():
            for axis in ("lon", "lat"):
                if Decimal(row[axis]) != Decimal(candidates[site][axis]):
                    raise ValueError(f"Coordinate mismatch for C{site:03d} ({axis})")
    if {int(row["radius"]) for row in features.values()} != {1000}:
        raise ValueError("Expected a 1000 m search radius")

    selected = set(recommendations)
    counts = (len(candidates), len(features), len(selected), len(selected & features.keys()))
    if counts != (302, 283, 12, 10) or selected - features.keys() != {6, 14}:
        raise ValueError(f"Unexpected candidate sample or recommendation IDs: {counts}")
    return candidates, features, selected


def tex_count(value):
    return f"{value:,}".replace(",", r"\,")


def category_data(features):
    counts = [sum(int(row[key]) for row in features.values()) for key in CATEGORIES]
    classifiable = sum(counts)
    total = sum(int(row["poi_total"]) for row in features.values())
    if (classifiable, total) != (45236, 45304):
        raise ValueError(f"Unexpected POI totals: {(classifiable, total)}")

    coords = " ".join(f"({count},{y})" for y, count in enumerate(counts))
    lines = [r"\addplot[only marks, mark=*, mark size=2.4pt, PoiBlue] coordinates {" + coords + "};"]
    for y, count in enumerate(counts):
        percent = 100 * count / classifiable
        display = f"{tex_count(count)}（{percent:.2f}\\%）"
        lines.append(rf"\node[anchor=west,inner xsep=1pt] at (axis cs:47000,{y}) {{{display}}};")
    return lines


def comparison_data(features, selected):
    lines = []
    plots = {"recommended": [], "other": []}
    for y, key in enumerate(COMPARISON):
        values = {site: float(row[key]) for site, row in features.items()}
        raw = [mean(value for site, value in values.items() if (site in selected) == group)
               for group in (True, False)]
        maximum = max(values.values())
        recommended, other = [value / maximum for value in raw]
        lines.append(f"% {key}: max = {maximum:g}; raw means = {raw[0]:.8f}, {raw[1]:.8f}")
        plots["recommended"].append(f"({recommended:.7f},{y - .16:.2f})")
        plots["other"].append(f"({other:.7f},{y + .16:.2f})")
        lines.extend([
            rf"\node[poi value] at (axis cs:1.090,{y}) {{{recommended:.2f}}};",
            rf"\node[poi value] at (axis cs:1.238,{y}) {{{other:.2f}}};",
        ])
    for group, coords in plots.items():
        lines.append(rf"\addplot[poi {group}] coordinates {{" + " ".join(coords) + "};")
    return lines


def histogram_data(features):
    values = [Decimal(row["poi_mix_index"]) for row in features.values()]
    counts = Counter(int(value * 20) for value in values)
    if not (0 <= min(values) <= max(values) < Decimal("0.65")):
        raise ValueError("Mix index falls outside the displayed histogram bins")
    average = mean(values)
    deviation = pstdev(values)
    skew = mean(((value - average) / deviation) ** 3 for value in values)
    intervals = " ".join(f"({i / 20:.2f},{counts[i]})" for i in range(13))
    return [
        f"% N = {len(values)}, mean = {average:.12f}, moment skewness = {skew:.12f}.",
        r"\addplot[ybar interval,fill=PoiBlue,draw=white,line width=.45pt] coordinates {",
        f"  {intervals} (0.65,0)",
        "};",
        rf"\draw[white,line width=1.55pt] (axis cs:{average:.9f},0)--(axis cs:{average:.9f},50);",
        rf"\draw[black,densely dashed,line width=.75pt] (axis cs:{average:.9f},0)--(axis cs:{average:.9f},50);",
        rf"\node[anchor=west,inner sep=2pt] at (axis cs:{average:.9f},50) {{均值 {average:.3f}}};",
    ]


def spatial_data(candidates, features, selected):
    # Equirectangular conversion around the midpoint latitude, with a sample-relative origin.
    longitudes = {site: float(row["lon"]) for site, row in candidates.items()}
    latitudes = {site: float(row["lat"]) for site, row in candidates.items()}
    origin_lon, origin_lat = min(longitudes.values()), min(latitudes.values())
    reference_lat = (origin_lat + max(latitudes.values())) / 2
    km_per_degree = 111.195  # Mean Earth radius 6371.0 km, rounded per degree.
    positions = {}
    for site in sorted(candidates):
        east = (longitudes[site] - origin_lon) * km_per_degree * cos(radians(reference_lat))
        north = (latitudes[site] - origin_lat) * km_per_degree
        positions[site] = f"{east:.3f} {north:.3f}"

    commercial = {site: int(row["poi_commercial"]) for site, row in features.items()}
    if min(commercial.values()) <= 0 or max(commercial.values()) != 193:
        raise ValueError("Commercial counts disagree with the map scale or zero-count note")

    lines = [
        f"% Origin: {origin_lon:g} E, {origin_lat:g} N; reference latitude {reference_lat:g} N.",
        r"\addplot[scatter,only marks,scatter src=explicit,mark=*,mark size=1.45pt,",
        r"  scatter/use mapped color={draw=PoiBlue!80!black,fill=mapped color,line width=.25pt}]",
        r"  table[meta=count] {",
        "east north count",
    ]
    lines.extend(f"{point} {commercial[site]}" for site, point in positions.items() if site in commercial)
    lines.append("};")

    other_missing = candidates.keys() - features.keys() - selected
    selected_missing = selected - features.keys()
    for style, sites in (("missing", other_missing), ("halo", selected),
                         ("selected", selected), ("missing", selected_missing)):
        lines.append(rf"\addplot[poi {style}] table[x=east,y=north] {{")
        lines.append("east north")
        lines.extend(positions[site] for site in sorted(sites))
        lines.append("};")

    # Labels are placed away from the nearest selected points, in typographic pt.
    label_offsets = {
        3: (6, 6), 6: (-8, 0), 8: (-6, 8), 11: (-8, 0),
        14: (8, 0), 19: (8, 0), 20: (-8, 0), 24: (8, 0),
        32: (8, 0), 38: (0, -8), 50: (-8, 0), 65: (8, 0),
    }
    for site in sorted(selected):
        east, north = positions[site].split()
        dx, dy = label_offsets[site]
        anchor_map = {(8, 0): "west", (-8, 0): "east", (0, 8): "south", (0, -8): "north",
                      (6, 6): "south west", (-6, 8): "south east"}
        anchor = anchor_map[(dx, dy)]
        lines.append(rf"\node[poi site id,anchor={anchor},xshift={dx}pt,yshift={dy}pt] "
                     rf"at (axis cs:{east},{north}) {{C{site:03d}}};")
    return lines


def heatmap_data(features, selected):
    maxima = [max(int(row[key]) for row in features.values()) for key in CATEGORIES]
    columns = ["commercial", "industry", "residential", "public", "charging", "transport"]
    lines = ["% Column maxima over all 283 valid candidate sites: " + ", ".join(map(str, maxima)) + "."]
    rows = []
    for index, site in enumerate(sorted(selected)):
        lines.append(rf"\node[anchor=east,inner xsep=2pt] at (-.56,-{index}) {{C{site:03d}}};")
        if site in features:
            counts = [features[site][key] for key in CATEGORIES]
            rows.append("/".join([str(index), *counts]))
        else:
            lines.append(rf"\PoiMissingRow{{{index}}}")
    variables = "/".join([r"\row", *("\\" + col for col in columns)])
    lines.append(rf"\foreach {variables} in {{")
    lines.append("  " + ",\n  ".join(rows))
    lines.append("}{")
    for index, (col, maximum) in enumerate(zip(columns, maxima, strict=True)):
        lines.append(rf"  \PoiHeatCell{{{index}}}{{\row}}{{\{col}}}{{{maximum}}}")
    lines.append("}")
    return lines


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=(ROOT / PATHS["fullSystemArchive"]).resolve())
    parser.add_argument("--check", action="store_true", help="Verify the embedded archive blocks without writing")
    options = parser.parse_args()
    candidates, features, selected = load_archive(options.archive)
    data = {
        "category_distribution": category_data(features),
        "recommended_vs_others": comparison_data(features, selected),
        "mix_distribution": histogram_data(features),
        "spatial_distribution": spatial_data(candidates, features, selected),
        "site_profile_heatmap": heatmap_data(features, selected),
    }

    changed = {}
    for name, block in data.items():
        path = FIGURES / f"fig_poi_{name}.tex"
        original = path.read_text(encoding="utf-8")
        before, body = original.split(BEGIN)
        _, after = body.split(END)
        rendered = before + BEGIN + "\n".join(block) + "\n" + END + after
        if rendered != original:
            changed[path] = rendered
    if options.check and changed:
        parser.exit(1, "Out-of-date blocks: " + ", ".join(path.name for path in changed) + "\n")
    for path, rendered in changed.items():
        path.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"{len(data)} POI figures checked for archive {RUN_ID}; {len(changed)} updated.")


if __name__ == "__main__":
    main()
