from __future__ import annotations

import argparse

from urbanev_stwma.dynamic_update import DynamicUpdateConfig, run_dynamic_update, run_scheduler


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="UrbanEV-STWMA dynamic update runner")
    parser.add_argument("--data-dir", default=None, help="UrbanEV 数据目录")
    parser.add_argument("--state-dir", default="dynamic_state", help="模型注册表和历史台账目录")
    parser.add_argument("--output-root", default="outputs_dynamic", help="动态运行输出根目录")
    parser.add_argument("--trigger", default="manual", choices=["manual", "daily", "weekly", "monthly", "quarterly", "event"])
    parser.add_argument("--horizon", type=int, default=168)
    parser.add_argument("--population", type=int, default=36)
    parser.add_argument("--iterations", type=int, default=45)
    parser.add_argument("--budget", type=float, default=85_000_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--interval-seconds", type=int, default=0, help="大于 0 时进入循环调度")
    parser.add_argument("--max-runs", type=int, default=1, help="循环调度最大运行次数；0 表示不限次数")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    config = DynamicUpdateConfig(
        data_dir=args.data_dir,
        state_dir=args.state_dir,
        output_root=args.output_root,
        horizon=args.horizon,
        population_size=args.population,
        iterations=args.iterations,
        budget=args.budget,
        random_seed=args.seed,
    )
    if args.interval_seconds > 0:
        run_scheduler(config, args.trigger, args.interval_seconds, None if args.max_runs == 0 else args.max_runs)
        return
    result = run_dynamic_update(config, trigger=args.trigger)
    print("UrbanEV-STWMA dynamic update completed.")
    print(f"run_id: {result.run_id}")
    print(f"model_version: {result.model_version}")
    print(f"output_dir: {result.output_dir}")
    print(f"model_card: {result.model_card}")
    print(f"update_report: {result.update_report}")
    print(f"schedule_policy: {result.schedule_policy}")


if __name__ == "__main__":
    main()
