from __future__ import annotations

import argparse
import sys

from .config import AmapPOIConfig, CandidateConfig, EvaluationConfig, ForecastConfig, WMAConfig
from .pipeline import PipelineConfig, run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="UrbanEV-STWMA charging station siting pipeline")
    parser.add_argument("--data-dir", default=None, help="标准化 UrbanEV 数据目录；为空时使用合成数据演示")
    parser.add_argument("--output", default="outputs", help="输出目录")
    parser.add_argument("--zones", type=int, default=275, help="合成数据交通分区数")
    parser.add_argument("--days", type=int, default=60, help="合成需求历史天数")
    parser.add_argument("--stations", type=int, default=1682, help="合成现有充电站数量")
    parser.add_argument("--horizon", type=int, default=168, help="预测小时数")
    parser.add_argument("--population", type=int, default=36, help="WMA 种群规模")
    parser.add_argument("--iterations", type=int, default=45, help="WMA 迭代次数")
    parser.add_argument("--budget", type=float, default=85_000_000, help="总预算")
    parser.add_argument("--seed", type=int, default=42, help="随机种子")
    parser.add_argument("--amap-key", default="", help="高德 Web 服务 API Key（启用真实 POI 采集）")
    parser.add_argument("--amap-radii", default="1000", help="POI 搜索半径（米），逗号分隔，默认 1000")
    parser.add_argument("--amap-cache-dir", default="amap_poi_cache", help="POI API 缓存目录")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    radii = tuple(int(r.strip()) for r in args.amap_radii.split(",") if r.strip()) or (1000,)
    config = PipelineConfig(
        data_dir=args.data_dir,
        output_dir=args.output,
        zones=args.zones,
        days=args.days,
        station_count=args.stations,
        random_seed=args.seed,
        forecast=ForecastConfig(horizon=args.horizon),
        candidate=CandidateConfig(),
        wma=WMAConfig(
            population_size=args.population,
            iterations=args.iterations,
            budget=args.budget,
            random_seed=args.seed,
        ),
        evaluation=EvaluationConfig(),
        amap_poi=AmapPOIConfig(
            api_key=args.amap_key,
            radii=radii,
            cache_dir=args.amap_cache_dir,
        ),
    )
    result = run_pipeline(config)
    files = result["files"]
    ranked = result["ranked"]
    best = ranked[0] if ranked else None
    print("UrbanEV-STWMA pipeline completed.")
    if best:
        print(
            f"Best plan: {best.label}, score={best.topsis_score}, "
            f"coverage={best.plan.demand_coverage:.2%}, cost={best.plan.total_cost:,.2f}"
        )
    print("Outputs:")
    for name, path in files.items():
        print(f"  {name}: {path}")


if __name__ == "__main__":
    main(sys.argv[1:])
