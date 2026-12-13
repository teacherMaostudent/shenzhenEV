"""Compare a faithful rerun output dir against the archived outputs_full_system.

Reports per-file presence and key numeric deltas. Read-only.
Usage:
  python -I compare_rerun.py <rerun_dir> <archive_dir>
"""
from __future__ import annotations
import csv
import json
import sys
from pathlib import Path


def load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def csv_rows(p):
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def num(x):
    try:
        return float(x)
    except Exception:
        return None


def cmp_summary(a, b, out):
    ka = ("zones", "stations", "candidates", "pareto_plans")
    out.append("## summary.json scalars")
    for k in ka:
        out.append(f"- {k}: archive={a.get(k)} rerun={b.get(k)}")
    am = a.get("forecast_metrics") or {}
    bm = b.get("forecast_metrics") or {}
    out.append("## forecast_metrics")
    for k in sorted(set(am) | set(bm)):
        av, bv = am.get(k), bm.get(k)
        d = ""
        if num(av) is not None and num(bv) is not None:
            d = f"  delta={num(bv)-num(av):.6g}"
        out.append(f"- {k}: archive={av} rerun={bv}{d}")
    ab = a.get("best_plan") or {}
    bb = b.get("best_plan") or {}
    out.append("## best_plan")
    for k in ("label", "selected_sites", "total_cost", "demand_coverage",
              "average_service_distance_km", "topsis_score"):
        av, bv = ab.get(k), bb.get(k)
        d = ""
        if num(av) is not None and num(bv) is not None:
            d = f"  delta={num(bv)-num(av):.6g}"
        out.append(f"- {k}: archive={av} rerun={bv}{d}")


def cmp_csv_counts(a, b, name, out):
    pa, pb = Path(a) / name, Path(b) / name
    if not pa.exists() or not pb.exists():
        out.append(f"- {name}: missing (archive={pa.exists()} rerun={pb.exists()})")
        return
    ra, rb = csv_rows(pa), csv_rows(pb)
    out.append(f"- {name}: archive_rows={len(ra)} rerun_rows={len(rb)}")


def cmp_recommended(a, b, out):
    ra = csv_rows(Path(a) / "recommended_sites.csv")
    rb = csv_rows(Path(b) / "recommended_sites.csv")
    out.append("## recommended_sites.csv")
    out.append(f"- rows archive={len(ra)} rerun={len(rb)}")
    sa = sum(num(r["recommended_chargers"]) or 0 for r in ra)
    sb = sum(num(r["recommended_chargers"]) or 0 for r in rb)
    out.append(f"- chargers sum archive={sa} rerun={sb} delta={sb-sa:.6g}")
    ca = sum(num(r["build_cost"]) or 0 for r in ra) + sum(num(r["operation_cost"]) or 0 for r in ra)
    cb = sum(num(r["build_cost"]) or 0 for r in rb) + sum(num(r["operation_cost"]) or 0 for r in rb)
    out.append(f"- total cost archive={ca:.2f} rerun={cb:.2f} delta={cb-ca:.6g}")
    # selected site_id set
    ids_a = {r["site_id"] for r in ra}
    ids_b = {r["site_id"] for r in rb}
    out.append(f"- site_id sets equal={ids_a==ids_b} only_archive={ids_a-ids_b} only_rerun={ids_b-ids_a}")


def cmp_ablation(a, b, out):
    pa = Path(a) / "planning_enhancement" / "ablation_summary.csv"
    pb = Path(b) / "planning_enhancement" / "ablation_summary.csv"
    if not pa.exists() or not pb.exists():
        out.append("## ablation: missing")
        return
    ra, rb = csv_rows(pa), csv_rows(pb)
    out.append("## ablation_summary.csv")
    out.append(f"- rows archive={len(ra)} rerun={len(rb)}")
    keys = ("estimated_MAE", "estimated_RMSE", "estimated_MAPE",
            "estimated_Peak_MAE", "estimated_coverage",
            "estimated_average_service_distance_km", "estimated_TOPSIS")
    maxd = 0.0
    for xa, xb in zip(ra, rb):
        for k in keys:
            d = abs((num(xa.get(k)) or 0) - (num(xb.get(k)) or 0))
            maxd = max(maxd, d)
    out.append(f"- max abs delta across cells={maxd:.6g}")


def main():
    rerun, archive = Path(sys.argv[1]), Path(sys.argv[2])
    out = ["# 忠实重跑 vs 归档 对照", f"- rerun={rerun}", f"- archive={archive}", ""]
    sa = load_json(archive / "summary.json")
    sbp = rerun / "summary.json"
    if not sbp.exists():
        out.append("rerun summary.json missing — run may still be in progress or failed.")
    else:
        sb = load_json(sbp)
        cmp_summary(sa, sb, out)
        out.append("")
        cmp_recommended(archive, rerun, out)
        out.append("")
        cmp_csv_counts(archive, rerun, "plan_ranking.csv", out)
        cmp_ablation(archive, rerun, out)
    (rerun / "compare_vs_archive.md").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
