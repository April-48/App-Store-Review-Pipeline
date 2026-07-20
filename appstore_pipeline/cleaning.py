"""Raw-to-clean transformations for App Store review data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from appstore_pipeline.models import CleaningConfig, CleaningResult
from appstore_pipeline.storage import (
    DELIVERY_REVIEW_COLUMNS,
    ensure_parent,
    read_json_records,
    to_delivery_review_record,
)


def run_cleaning(config: CleaningConfig) -> CleaningResult:
    df = load_raw_reviews(config.raw_csv_path, config.raw_jsonl_fallback_path)
    raw_count = len(df)

    df = normalize_delivery_schema(df)
    missing_text_count = count_blank(df["review_text"])
    missing_title_count = count_blank(df["title"])
    missing_version_count = count_blank(df["version"])

    cleaned, duplicate_count, details = clean_dataframe(df)

    ensure_parent(config.clean_csv_output_path)
    ensure_parent(config.summary_output_path)
    cleaned.to_csv(config.clean_csv_output_path, index=False)
    write_cleaning_summary(
        config.summary_output_path,
        raw_count=raw_count,
        clean_count=len(cleaned),
        duplicate_count=duplicate_count,
        missing_text_count=missing_text_count,
        missing_title_count=missing_title_count,
        missing_version_count=missing_version_count,
        details=details,
    )

    return CleaningResult(
        raw_count=raw_count,
        clean_count=len(cleaned),
        duplicate_count=duplicate_count,
        missing_text_count=missing_text_count,
        missing_title_count=missing_title_count,
        missing_version_count=missing_version_count,
        clean_csv_output_path=config.clean_csv_output_path,
        summary_output_path=config.summary_output_path,
    )


def load_raw_reviews(raw_csv_path: str, jsonl_fallback_path: str) -> pd.DataFrame:
    raw_csv = Path(raw_csv_path)
    if raw_csv.exists():
        return pd.read_csv(raw_csv)

    fallback = Path(jsonl_fallback_path)
    if not fallback.exists():
        raise FileNotFoundError(
            f"No raw input found. Expected {raw_csv_path} or {jsonl_fallback_path}."
        )

    records = [
        to_delivery_review_record(record)
        for record in read_json_records(str(fallback))
    ]
    df = pd.DataFrame(records, columns=DELIVERY_REVIEW_COLUMNS)
    ensure_parent(raw_csv_path)
    df.to_csv(raw_csv_path, index=False)
    return df


def normalize_delivery_schema(df: pd.DataFrame) -> pd.DataFrame:
    normalized = df.copy()
    aliases = {
        "target_category": "category",
        "primary_genre": "category",
        "review": "review_text",
        "app_version": "version",
    }
    for source, target in aliases.items():
        if target not in normalized.columns and source in normalized.columns:
            normalized[target] = normalized[source]

    for column in DELIVERY_REVIEW_COLUMNS:
        if column not in normalized.columns:
            normalized[column] = pd.NA

    normalized = normalized[DELIVERY_REVIEW_COLUMNS].copy()
    for column in [
        "app_name",
        "app_id",
        "category",
        "country",
        "review_id",
        "title",
        "review_text",
        "version",
        "user_name",
        "source",
        "collected_at",
    ]:
        normalized[column] = normalized[column].fillna("").astype(str).str.strip()

    normalized["source"] = normalized["source"].replace("", "apple_app_store")
    normalized["rating"] = pd.to_numeric(normalized["rating"], errors="coerce")
    normalized["review_date"] = pd.to_datetime(
        normalized["review_date"],
        errors="coerce",
        utc=True,
    )
    normalized["collected_at"] = pd.to_datetime(
        normalized["collected_at"],
        errors="coerce",
        utc=True,
    )
    return normalized


def clean_dataframe(df: pd.DataFrame) -> tuple[pd.DataFrame, int, dict[str, int]]:
    working = df.copy()
    before_exact = len(working)
    working = working.drop_duplicates()
    exact_duplicate_count = before_exact - len(working)

    nonblank_review_id = working["review_id"].str.strip().ne("")
    duplicate_review_id_mask = nonblank_review_id & working.duplicated(
        subset=["review_id"],
        keep="first",
    )
    review_id_duplicate_count = int(duplicate_review_id_mask.sum())
    working = working.loc[~duplicate_review_id_mask].copy()

    working["_review_text_key"] = (
        working["review_text"].str.lower().str.replace(r"\s+", " ", regex=True).str.strip()
    )
    duplicate_content_mask = working.duplicated(
        subset=["app_id", "_review_text_key", "rating", "review_date"],
        keep="first",
    )
    content_duplicate_count = int(duplicate_content_mask.sum())
    working = working.loc[~duplicate_content_mask].copy()

    invalid_rating_mask = ~working["rating"].between(1, 5, inclusive="both")
    invalid_date_mask = working["review_date"].isna()
    invalid_app_id_mask = working["app_id"].str.strip().eq("")
    missing_text_mask = working["review_text"].str.strip().eq("")
    invalid_mask = (
        invalid_rating_mask | invalid_date_mask | invalid_app_id_mask | missing_text_mask
    )
    invalid_removed_count = int(invalid_mask.sum())
    working = working.loc[~invalid_mask].copy()

    working["rating"] = working["rating"].astype("int64")
    working["review_date"] = working["review_date"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    working["collected_at"] = working["collected_at"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    working["collected_at"] = working["collected_at"].fillna("")

    working = working.drop(columns=["_review_text_key"])
    duplicate_count = (
        exact_duplicate_count + review_id_duplicate_count + content_duplicate_count
    )
    details = {
        "exact_duplicate_count": exact_duplicate_count,
        "review_id_duplicate_count": review_id_duplicate_count,
        "content_duplicate_count": content_duplicate_count,
        "invalid_rating_count": int(invalid_rating_mask.sum()),
        "invalid_date_count": int(invalid_date_mask.sum()),
        "invalid_app_id_count": int(invalid_app_id_mask.sum()),
        "invalid_or_empty_removed_count": invalid_removed_count,
    }
    return working[DELIVERY_REVIEW_COLUMNS], duplicate_count, details


def count_blank(series: pd.Series) -> int:
    return int((series.isna() | series.fillna("").astype(str).str.strip().eq("")).sum())


def write_cleaning_summary(
    path: str,
    *,
    raw_count: int,
    clean_count: int,
    duplicate_count: int,
    missing_text_count: int,
    missing_title_count: int,
    missing_version_count: int,
    details: dict[str, int],
) -> None:
    summary: dict[str, Any] = {
        "raw_count": raw_count,
        "clean_count": clean_count,
        "duplicate_count": duplicate_count,
        "missing_text_count": missing_text_count,
        "missing_title_count": missing_title_count,
        "missing_version_count": missing_version_count,
    }
    summary.update(details)
    pd.DataFrame([summary]).to_csv(path, index=False)
