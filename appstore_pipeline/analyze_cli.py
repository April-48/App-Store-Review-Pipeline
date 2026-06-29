"""Command-line interface for EDA/report generation."""

from __future__ import annotations

import argparse

from appstore_pipeline.analysis import run_analysis
from appstore_pipeline.models import AnalysisConfig


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Analyze cleaned App Store review data.")
    parser.add_argument("--input", default="data/processed/apple_reviews_clean.csv")
    parser.add_argument(
        "--processed-out",
        default="data/processed/apple_reviews_analyzed.parquet",
    )
    parser.add_argument("--csv-out", default="data/processed/apple_reviews_analyzed.csv")
    parser.add_argument("--report-out", default="reports/apple_app_store_reviews_eda.md")
    parser.add_argument("--figures-dir", default="outputs/charts")
    parser.add_argument("--summary-out", default="outputs/summary_stats.csv")
    parser.add_argument("--language-sample-size", type=int, default=10000)
    return parser.parse_args()


def build_config(args: argparse.Namespace) -> AnalysisConfig:
    return AnalysisConfig(
        input_path=args.input,
        processed_output_path=args.processed_out,
        csv_output_path=args.csv_out,
        report_output_path=args.report_out,
        figures_dir=args.figures_dir,
        summary_output_path=args.summary_out,
        language_sample_size=args.language_sample_size,
    )


def main() -> int:
    args = parse_args()
    result = run_analysis(build_config(args))
    print(f"Rows analyzed: {result.row_count:,}")
    print(f"Processed parquet: {result.processed_output_path}")
    print(f"Processed CSV: {result.csv_output_path}")
    print(f"Summary stats: {result.summary_output_path}")
    print(f"Report: {result.report_output_path}")
    print(f"Figures: {result.figures_dir}")
    return 0
