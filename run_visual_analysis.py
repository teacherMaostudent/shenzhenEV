from __future__ import annotations

import argparse
import json

from urbanev_stwma.visual_analysis import generate_visual_analysis


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate thesis-ready visual analysis figures for UrbanEV-STWMA")
    parser.add_argument("--output-dir", default="outputs_full_system")
    parser.add_argument("--state-dir", default="dynamic_state")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    result = generate_visual_analysis(args.output_dir, args.state_dir)
    print("UrbanEV-STWMA visual analysis completed.")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
