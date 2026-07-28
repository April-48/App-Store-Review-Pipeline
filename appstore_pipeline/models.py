"""Shared configuration and data models for the pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class AppSeed:
    """Input seed used to resolve an App Store app."""

    term: str
    target_category: str = ""
    app_id: str = ""
    country: str = ""


@dataclass(frozen=True)
class CollectionConfig:
    """Runtime settings for App Store review collection."""

    app_seed_path: str = "config/apps.yaml"
    country: str = "us"
    target_reviews: int = 10000
    append: bool = False
    max_new_reviews: int | None = None
    per_app: int = 300
    max_pages: int = 10
    sleep_seconds: float = 0.35
    timeout_seconds: float = 20.0
    refresh_metadata: bool = False
    review_output_path: str = "data/raw/appstore_reviews_raw.jsonl"
    raw_csv_output_path: str = "data/raw/apple_reviews_raw.csv"
    metadata_output_path: str = "data/raw/app_metadata.jsonl"
    state_output_path: str = "data/raw/collection_state.json"


@dataclass(frozen=True)
class CollectionResult:
    """Summary of one collection run."""

    run_started_at: datetime
    run_finished_at: datetime
    mode: str
    country: str
    apps_requested: int
    apps_resolved: int
    existing_reviews_before_run: int
    new_reviews_this_run: int
    total_reviews_after_run: int
    target_reviews: int
    max_new_reviews: int | None
    per_app: int
    max_pages: int
    output: str
    raw_csv_output: str
    metadata_output: str
    source_requests: int = 0
    source_request_attempts: int = 0
    source_request_successes: int = 0
    source_request_failures: int = 0
    source_not_found_responses: int = 0
    app_lookup_requests: int = 0
    review_page_requests: int = 0
    review_pages_with_reviews: int = 0
    review_pages_empty: int = 0

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["run_started_at"] = self.run_started_at.isoformat()
        result["run_finished_at"] = self.run_finished_at.isoformat()
        return result


@dataclass(frozen=True)
class AnalysisConfig:
    """Runtime settings for EDA/report generation."""

    input_path: str = "data/processed/apple_reviews_clean.csv"
    processed_output_path: str = "data/processed/apple_reviews_analyzed.parquet"
    csv_output_path: str = "data/processed/apple_reviews_analyzed.csv"
    report_output_path: str = "reports/apple_app_store_reviews_eda.md"
    figures_dir: str = "outputs/charts"
    summary_output_path: str = "outputs/summary_stats.csv"
    language_sample_size: int = 10000


@dataclass(frozen=True)
class AnalysisResult:
    """Summary of one EDA/report run."""

    row_count: int
    processed_output_path: str
    csv_output_path: str
    report_output_path: str
    figures_dir: str
    summary_output_path: str


@dataclass(frozen=True)
class CleaningConfig:
    """Runtime settings for raw-to-clean review processing."""

    raw_csv_path: str = "data/raw/apple_reviews_raw.csv"
    raw_jsonl_fallback_path: str = "data/raw/appstore_reviews_raw.jsonl"
    clean_csv_output_path: str = "data/processed/apple_reviews_clean.csv"
    summary_output_path: str = "outputs/cleaning_summary.csv"


@dataclass(frozen=True)
class CleaningResult:
    """Summary of one cleaning run."""

    raw_count: int
    clean_count: int
    duplicate_count: int
    missing_text_count: int
    missing_title_count: int
    missing_version_count: int
    clean_csv_output_path: str
    summary_output_path: str
