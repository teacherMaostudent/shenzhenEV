from __future__ import annotations

import argparse
import json

from urbanev_stwma.visual_data_export import export_visual_chart_data


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Export source data for UrbanEV-STWMA thesis figures")
    parser.add_argument("--output-dir", default="outputs_full_system")
    parser.add_argument("--state-dir", default="dynamic_state")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    result = export_visual_chart_data(args.output_dir, args.state_dir)
    print("UrbanEV-STWMA chart source data exported.")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
