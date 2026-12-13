from __future__ import annotations

import argparse
import json
import os

from urbanev_stwma.full_system import FullSystemConfig, run_full_system


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the complete UrbanEV-STWMA system")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--output", default="outputs_full_system")
    parser.add_argument("--state-dir", default="dynamic_state")
    parser.add_argument("--dynamic-output-root", default="outputs_dynamic")
    parser.add_argument("--horizon", type=int, default=168)
    parser.add_argument("--population", type=int, default=36)
    parser.add_argument("--iterations", type=int, default=45)
    parser.add_argument("--budget", type=float, default=85_000_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--enable-mysql", action="store_true")
    parser.add_argument("--mysql-host", default="127.0.0.1")
    parser.add_argument("--mysql-port", type=int, default=3306)
    parser.add_argument("--mysql-user", default="root")
    parser.add_argument("--mysql-password", default=None)
    parser.add_argument("--mysql-database", default="urbanev_stwma")
    parser.add_argument("--mysql-raw-scope", choices=["official", "all", "none"], default="official")
    parser.add_argument("--skip-charge5min-schema", action="store_true")
    parser.add_argument("--validate-charge5min-sample", action="store_true")
    parser.add_argument("--charge5min-sample-stations", type=int, default=2)
    parser.add_argument("--charge5min-sample-time-rows", type=int, default=10)
    parser.add_argument("--run-dynamic", action="store_true")
    parser.add_argument("--dynamic-trigger", choices=["manual", "daily", "weekly", "monthly", "quarterly", "event"], default="manual")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    password = args.mysql_password
    if password is None:
        password = os.getenv("MYSQL_PASSWORD", os.getenv("MYSQL_PWD", ""))
    manifest = run_full_system(
        FullSystemConfig(
            data_dir=args.data_dir,
            output_dir=args.output,
            state_dir=args.state_dir,
            dynamic_output_root=args.dynamic_output_root,
            horizon=args.horizon,
            population_size=args.population,
            iterations=args.iterations,
            budget=args.budget,
            random_seed=args.seed,
            enable_mysql=args.enable_mysql,
            mysql_host=args.mysql_host,
            mysql_port=args.mysql_port,
            mysql_user=args.mysql_user,
            mysql_password=password,
            mysql_database=args.mysql_database,
            mysql_raw_scope=args.mysql_raw_scope,
            create_charge5min_schema=not args.skip_charge5min_schema,
            validate_charge5min_sample=args.validate_charge5min_sample,
            charge5min_sample_stations=args.charge5min_sample_stations,
            charge5min_sample_time_rows=args.charge5min_sample_time_rows,
            run_dynamic=args.run_dynamic,
            dynamic_trigger=args.dynamic_trigger,
        )
    )
    print("UrbanEV-STWMA full system completed.")
    print(json.dumps({k: manifest[k] for k in ["run_id", "inventory", "stage_status", "data_product_catalog", "scientific_contribution_report"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
