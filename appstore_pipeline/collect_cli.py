"""Command-line interface for App Store review collection."""

from __future__ import annotations

import argparse
import logging

from appstore_pipeline.collector import run_collection
from appstore_pipeline.logging_utils import configure_logging
from appstore_pipeline.models import CollectionConfig


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect Apple App Store reviews and save JSONL output."
    )
    parser.add_argument(
        "--apps",
        default="config/apps.yaml",
        help="YAML or CSV app list. YAML fields: app_name, app_id, category, country.",
    )
    parser.add_argument(
        "--country",
        default="us",
        help="Two-letter App Store country code, for example us.",
    )
    parser.add_argument(
        "--target-reviews",
        type=int,
        default=10000,
        help="Fresh-run target. Ignored by append mode unless --max-new-reviews is also set.",
    )
    parser.add_argument(
        "--append",
        action="store_true",
        help="Keep existing output and append only newly seen reviews.",
    )
    parser.add_argument(
        "--max-new-reviews",
        type=int,
        default=None,
        help="Append-mode cap for new reviews collected in this run.",
    )
    parser.add_argument(
        "--per-app",
        type=int,
        default=300,
        help="Maximum reviews to keep per app.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=10,
        help="Maximum Apple review RSS pages per app.",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=0.35,
        help="Seconds to sleep between Apple requests.",
    )
    parser.add_argument("--timeout", type=float, default=20.0, help="HTTP timeout in seconds.")
    parser.add_argument(
        "--refresh-metadata",
        action="store_true",
        help="Ignore cached app metadata and resolve all app seeds again.",
    )
    parser.add_argument(
        "--out",
        default="data/raw/appstore_reviews_raw.jsonl",
        help="Raw reviews JSONL output.",
    )
    parser.add_argument(
        "--raw-csv-out",
        default="data/raw/apple_reviews_raw.csv",
        help="Delivery-friendly raw reviews CSV output.",
    )
    parser.add_argument(
        "--metadata-out",
        default="data/raw/app_metadata.jsonl",
        help="Resolved app metadata JSONL output.",
    )
    parser.add_argument(
        "--state-out",
        default="data/raw/collection_state.json",
        help="Latest collection run summary JSON output.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return parser.parse_args()


def build_config(args: argparse.Namespace) -> CollectionConfig:
    return CollectionConfig(
        app_seed_path=args.apps,
        country=args.country,
        target_reviews=args.target_reviews,
        append=args.append,
        max_new_reviews=args.max_new_reviews,
        per_app=args.per_app,
        max_pages=args.max_pages,
        sleep_seconds=args.sleep,
        timeout_seconds=args.timeout,
        refresh_metadata=args.refresh_metadata,
        review_output_path=args.out,
        raw_csv_output_path=args.raw_csv_out,
        metadata_output_path=args.metadata_out,
        state_output_path=args.state_out,
    )


def main() -> int:
    args = parse_args()
    configure_logging(args.log_level)
    result = run_collection(build_config(args))
    logging.info("Collection finished: %s", result.to_dict())
    return 0
