"""Command-line interface for raw App Store review cleaning."""

from __future__ import annotations

import argparse

from appstore_pipeline.cleaning import run_cleaning
from appstore_pipeline.models import CleaningConfig


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Clean raw App Store review data.")
    parser.add_argument("--raw-csv", default="data/raw/apple_reviews_raw.csv")
    parser.add_argument(
        "--raw-jsonl-fallback",
        default="data/raw/appstore_reviews_raw.jsonl",
        help="Fallback input used when --raw-csv does not exist.",
    )
    parser.add_argument("--clean-out", default="data/processed/apple_reviews_clean.csv")
    parser.add_argument("--summary-out", default="outputs/cleaning_summary.csv")
    return parser.parse_args()


def build_config(args: argparse.Namespace) -> CleaningConfig:
    return CleaningConfig(
        raw_csv_path=args.raw_csv,
        raw_jsonl_fallback_path=args.raw_jsonl_fallback,
        clean_csv_output_path=args.clean_out,
        summary_output_path=args.summary_out,
    )


def main() -> int:
    args = parse_args()
    result = run_cleaning(build_config(args))
    print(f"Raw rows: {result.raw_count:,}")
    print(f"Clean rows: {result.clean_count:,}")
    print(f"Duplicates removed: {result.duplicate_count:,}")
    print(f"Clean CSV: {result.clean_csv_output_path}")
    print(f"Cleaning summary: {result.summary_output_path}")
    return 0
