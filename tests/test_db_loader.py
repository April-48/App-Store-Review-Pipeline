from __future__ import annotations

import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from sqlalchemy import create_engine, text

from appstore_pipeline.db.load_reviews import (
    apply_batch_limit,
    create_ingestion_run,
    load_cleaned_reviews,
    load_raw_reviews,
    load_status,
    new_load_stats,
    record_cleaning_exclusions,
    update_ingestion_run,
    upsert_source,
    validate_cleaned_row,
    validate_raw_row,
)


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_SQL = ROOT / "db" / "schema.sql"
DEFAULT_DATABASE_URL = (
    "postgresql://appstore_user:appstore_password@localhost:5432/appstore_reviews"
)


def test_apply_batch_limit_keeps_matching_clean_rows() -> None:
    raw_rows = [
        review_row(review_id="review-1", review_text="First review"),
        review_row(review_id="review-2", review_text="Second review"),
        review_row(review_id="review-3", review_text="Third review"),
    ]
    clean_rows = [
        review_row(review_id="review-3", review_text="Third review"),
        review_row(review_id="review-2", review_text="Second review"),
        review_row(review_id="review-1", review_text="First review"),
    ]

    limited_raw, limited_clean = apply_batch_limit(
        raw_rows=raw_rows,
        clean_rows=clean_rows,
        batch_size=2,
    )

    assert [row["review_id"] for row in limited_raw] == ["review-1", "review-2"]
    assert [row["review_id"] for row in limited_clean] == ["review-2", "review-1"]


def test_validation_catches_unloadable_rows() -> None:
    raw_errors = validate_raw_row(review_row(app_id="", rating="6"))
    cleaned_errors = validate_cleaned_row(review_row(review_text=""))

    assert ("missing_app_id", "Raw review is missing required app_id.") in raw_errors
    assert ("invalid_rating", "Raw review rating must be between 1 and 5.") in raw_errors
    assert (
        "missing_cleaned_text",
        "Cleaned review text is empty.",
    ) in cleaned_errors


@pytest.fixture()
def loader_conn():
    database_url = normalize_psycopg_url(
        os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL
    )
    schema_name = f"loader_test_{uuid.uuid4().hex}"

    try:
        admin_conn = psycopg.connect(database_url, autocommit=True)
    except psycopg.OperationalError as exc:
        if os.getenv("CI"):
            raise
        pytest.skip(f"PostgreSQL is not reachable for loader tests: {exc}")

    with admin_conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
        cur.execute(f'CREATE SCHEMA "{schema_name}"')
        cur.execute(f'SET search_path TO "{schema_name}", public')
        cur.execute(SCHEMA_SQL.read_text(encoding="utf-8"))

    engine = create_engine(normalize_sqlalchemy_url(database_url))
    conn = engine.connect()
    conn.execute(text(f'SET search_path TO "{schema_name}", public'))
    conn.commit()

    try:
        yield conn
    finally:
        conn.close()
        engine.dispose()
        with admin_conn.cursor() as cur:
            cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        admin_conn.close()


def test_repeated_database_load_is_idempotent(loader_conn) -> None:
    rows = [
        review_row(review_id="review-1", review_text="Really useful app"),
        review_row(review_id="review-2", review_text="Reliable daily workflow"),
    ]

    with loader_conn.begin():
        run_1, stats_1 = run_loader_batch(loader_conn, rows)
    with loader_conn.begin():
        run_2, stats_2 = run_loader_batch(loader_conn, rows)

    assert stats_1["raw_inserted"] == 2
    assert stats_1["cleaned_inserted"] == 2
    assert stats_2["raw_inserted"] == 0
    assert stats_2["raw_duplicate"] == 2
    assert stats_2["cleaned_inserted"] == 0
    assert stats_2["cleaned_duplicate"] == 2
    assert stats_2["ingestion_errors"] == 2

    assert scalar(loader_conn, "SELECT COUNT(*) FROM raw_reviews") == 2
    assert scalar(loader_conn, "SELECT COUNT(*) FROM cleaned_reviews") == 2
    assert scalar(loader_conn, "SELECT COUNT(*) FROM review_quality_flags") == 0
    assert scalar(loader_conn, "SELECT COUNT(*) FROM ingestion_runs") == 2
    assert scalar(
        loader_conn,
        "SELECT COUNT(*) FROM ingestion_errors WHERE run_id = :run_id",
        {"run_id": run_2},
    ) == 2
    assert scalar(
        loader_conn,
        "SELECT rows_duplicate FROM ingestion_runs WHERE run_id = :run_id",
        {"run_id": run_2},
    ) == 2
    assert scalar(
        loader_conn,
        """
        SELECT COUNT(*)
        FROM cleaned_reviews c
        JOIN raw_reviews r ON r.raw_review_id = c.raw_review_id
        WHERE r.run_id = :run_id
        """,
        {"run_id": run_1},
    ) == 2


def test_duplicate_content_is_excluded_and_recorded(loader_conn) -> None:
    rows = [
        review_row(review_id="", review_text="Same content", rating="5"),
        review_row(review_id="", review_text="Same content", rating="5"),
    ]

    with loader_conn.begin():
        _, stats = run_loader_batch(loader_conn, rows, clean_rows=[rows[0]])

    assert stats["raw_inserted"] == 1
    assert stats["raw_duplicate"] == 1
    assert scalar(loader_conn, "SELECT COUNT(*) FROM raw_reviews") == 1
    assert scalar(
        loader_conn,
        "SELECT COUNT(*) FROM ingestion_errors WHERE error_type = 'duplicate_content'",
    ) == 1


def test_invalid_raw_rows_are_recorded_without_breaking_the_batch(loader_conn) -> None:
    rows = [
        review_row(review_id="valid-review", review_text="Valid review text"),
        review_row(app_id="", review_id="missing-app", review_text="Cannot link app"),
        review_row(review_id="bad-rating", rating="6", review_text="Bad rating"),
    ]

    with loader_conn.begin():
        _, stats = run_loader_batch(loader_conn, rows, clean_rows=[rows[0]])

    assert stats["raw_inserted"] == 1
    assert stats["raw_failed"] == 2
    assert stats["ingestion_errors"] == 2
    assert scalar(loader_conn, "SELECT COUNT(*) FROM raw_reviews") == 1
    assert scalar(
        loader_conn,
        "SELECT COUNT(*) FROM ingestion_errors WHERE pipeline_stage = 'validation'",
    ) == 2


def test_raw_rows_excluded_by_cleaning_are_recorded(loader_conn) -> None:
    rows = [
        review_row(review_id="valid-review", review_text="Valid review text"),
        review_row(review_id="empty-review", review_text=""),
    ]
    clean_rows = [rows[0]]

    with loader_conn.begin():
        _, stats = run_loader_batch(loader_conn, rows, clean_rows=clean_rows)

    assert stats["raw_inserted"] == 2
    assert stats["cleaned_inserted"] == 1
    assert stats["cleaned_excluded"] == 1
    assert stats["ingestion_errors"] == 1
    assert scalar(loader_conn, "SELECT COUNT(*) FROM raw_reviews") == 2
    assert scalar(loader_conn, "SELECT COUNT(*) FROM cleaned_reviews") == 1
    assert scalar(
        loader_conn,
        """
        SELECT COUNT(*)
        FROM ingestion_errors
        WHERE pipeline_stage = 'cleaning'
          AND error_type = 'excluded_from_clean_output'
        """,
    ) == 1


def test_raw_only_load_does_not_mark_rows_as_cleaning_exclusions(loader_conn) -> None:
    rows = [
        review_row(review_id="raw-only-1", review_text="Stored without clean output"),
        review_row(review_id="raw-only-2", review_text="Another raw only row"),
    ]

    with loader_conn.begin():
        _, stats = run_loader_batch(
            loader_conn,
            rows,
            clean_rows=[],
            record_exclusions=False,
        )

    assert stats["raw_inserted"] == 2
    assert stats["cleaned_inserted"] == 0
    assert stats["cleaned_excluded"] == 0
    assert stats["ingestion_errors"] == 0
    assert scalar(loader_conn, "SELECT COUNT(*) FROM raw_reviews") == 2
    assert scalar(loader_conn, "SELECT COUNT(*) FROM cleaned_reviews") == 0
    assert scalar(
        loader_conn,
        """
        SELECT COUNT(*)
        FROM ingestion_errors
        WHERE pipeline_stage = 'cleaning'
        """,
    ) == 0


def test_new_cleaning_version_can_create_new_cleaned_records(loader_conn) -> None:
    rows = [
        review_row(review_id="versioned-1", review_text="Useful versioned review"),
        review_row(review_id="versioned-2", review_text="Second versioned review"),
    ]

    with loader_conn.begin():
        _, stats_1 = run_loader_batch(
            loader_conn,
            rows,
            cleaning_version="test_clean_v1",
        )
    with loader_conn.begin():
        _, stats_2 = run_loader_batch(
            loader_conn,
            rows,
            cleaning_version="test_clean_v2",
        )

    assert stats_1["raw_inserted"] == 2
    assert stats_1["cleaned_inserted"] == 2
    assert stats_2["raw_inserted"] == 0
    assert stats_2["raw_duplicate"] == 2
    assert stats_2["cleaned_inserted"] == 2
    assert stats_2["cleaned_duplicate"] == 0
    assert scalar(loader_conn, "SELECT COUNT(*) FROM raw_reviews") == 2
    assert scalar(loader_conn, "SELECT COUNT(*) FROM cleaned_reviews") == 4
    assert scalar(
        loader_conn,
        """
        SELECT COUNT(DISTINCT cleaning_version)
        FROM cleaned_reviews
        """,
    ) == 2


def run_loader_batch(
    conn,
    rows: list[dict[str, str]],
    clean_rows: list[dict[str, str]] | None = None,
    cleaning_version: str = "test_clean_v1",
    record_exclusions: bool = True,
) -> tuple[str, dict[str, int]]:
    source_id = upsert_source(conn)
    args = SimpleNamespace(
        batch_size=len(rows),
        config_path="config/apps.yaml",
        target_reviews=None,
        per_app=None,
        max_pages=None,
        sleep_seconds=None,
    )
    run_id = create_ingestion_run(
        conn,
        source_id=source_id,
        raw_rows_collected=len(rows),
        args=args,
    )
    stats = new_load_stats()
    load_raw_reviews(
        conn,
        source_id=source_id,
        run_id=run_id,
        rows=rows,
        stats=stats,
    )
    load_cleaned_reviews(
        conn,
        run_id=run_id,
        rows=rows if clean_rows is None else clean_rows,
        cleaning_version=cleaning_version,
        stats=stats,
    )
    if record_exclusions:
        record_cleaning_exclusions(
            conn,
            run_id=run_id,
            clean_rows=rows if clean_rows is None else clean_rows,
            stats=stats,
        )
    update_ingestion_run(
        conn,
        run_id=run_id,
        status=load_status(stats),
        rows_inserted=stats["raw_inserted"],
        rows_cleaned=stats["cleaned_inserted"],
        rows_duplicate=stats["raw_duplicate"],
        rows_excluded=(
            stats["raw_duplicate"] + stats["raw_excluded"] + stats["cleaned_excluded"]
        ),
        rows_failed=stats["raw_failed"] + stats["cleaned_failed"],
        rows_quality_flags=stats["quality_flags"],
    )
    return run_id, stats


def review_row(
    *,
    app_id: str = "6448311069",
    review_id: str = "review-1",
    rating: str = "5",
    review_text: str = "Useful review text",
) -> dict[str, str]:
    return {
        "app_name": "ChatGPT",
        "app_id": app_id,
        "category": "Productivity",
        "country": "us",
        "review_id": review_id,
        "rating": rating,
        "title": "Helpful",
        "review_text": review_text,
        "review_date": "2026-07-01T12:00:00Z",
        "version": "1.0",
        "user_name": "tester",
        "source": "apple_app_store",
        "collected_at": "2026-07-02T12:00:00Z",
    }


def scalar(conn, sql: str, params: dict[str, str] | None = None):
    return conn.execute(text(sql), params or {}).scalar_one()


def normalize_psycopg_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def normalize_sqlalchemy_url(url: str) -> str:
    if url.startswith("postgresql+psycopg://"):
        return url
    return url.replace("postgresql://", "postgresql+psycopg://", 1)
