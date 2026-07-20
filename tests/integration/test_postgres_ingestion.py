from __future__ import annotations

import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from sqlalchemy import create_engine, text

from appstore_pipeline.cleaning import run_cleaning
from appstore_pipeline.db.load_reviews import (
    create_ingestion_run,
    load_cleaned_reviews,
    load_raw_reviews,
    load_status,
    new_load_stats,
    read_csv,
    record_cleaning_exclusions,
    update_ingestion_run,
    upsert_source,
)
from appstore_pipeline.models import CleaningConfig


ROOT = Path(__file__).resolve().parents[2]
SCHEMA_SQL = ROOT / "db" / "schema.sql"
CONTROLLED_FIXTURE = ROOT / "tests" / "fixtures" / "controlled_reviews.json"
DEFAULT_DATABASE_URL = (
    "postgresql://appstore_user:appstore_password@localhost:5432/appstore_reviews"
)


@pytest.fixture()
def loader_conn():
    database_url = normalize_psycopg_url(
        os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL
    )
    schema_name = f"controlled_e2e_{uuid.uuid4().hex}"

    try:
        admin_conn = psycopg.connect(database_url, autocommit=True)
    except psycopg.OperationalError as exc:
        if os.getenv("CI"):
            raise
        pytest.skip(f"PostgreSQL is not reachable for controlled e2e test: {exc}")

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


def test_controlled_batch_loads_to_postgres_and_repeated_load_is_idempotent(
    tmp_path: Path,
    loader_conn,
) -> None:
    raw_csv, clean_csv = prepare_controlled_batch(tmp_path)

    with loader_conn.begin():
        run_1, first_stats = run_loading_pipeline(loader_conn, raw_csv, clean_csv)
    first_counts = table_counts(loader_conn)
    first_relationships = relationship_counts(loader_conn)
    loader_conn.commit()

    with loader_conn.begin():
        run_2, second_stats = run_loading_pipeline(loader_conn, raw_csv, clean_csv)
    second_counts = table_counts(loader_conn)
    second_relationships = relationship_counts(loader_conn)

    assert first_stats == {
        "raw_inserted": 46,
        "raw_duplicate": 2,
        "raw_excluded": 0,
        "raw_failed": 2,
        "cleaned_inserted": 44,
        "cleaned_duplicate": 0,
        "cleaned_upserted": 44,
        "cleaned_excluded": 2,
        "cleaned_failed": 0,
        "quality_flags": 11,
        "ingestion_errors": 6,
    }
    assert second_stats == {
        "raw_inserted": 0,
        "raw_duplicate": 48,
        "raw_excluded": 0,
        "raw_failed": 2,
        "cleaned_inserted": 0,
        "cleaned_duplicate": 44,
        "cleaned_upserted": 0,
        "cleaned_excluded": 0,
        "cleaned_failed": 0,
        "quality_flags": 0,
        "ingestion_errors": 50,
    }

    assert first_counts == {
        "sources": 1,
        "app_categories": 2,
        "apps": 3,
        "ingestion_runs": 1,
        "raw_reviews": 46,
        "cleaned_reviews": 44,
        "review_quality_flags": 11,
        "ingestion_errors": 6,
    }
    assert second_counts == {
        **first_counts,
        "ingestion_runs": 2,
        "ingestion_errors": 56,
    }
    assert first_relationships == {
        "orphan_apps": 0,
        "orphan_raw_reviews": 0,
        "orphan_cleaned_reviews": 0,
        "orphan_quality_flags": 0,
        "reviews_without_valid_run": 0,
    }
    assert second_relationships == first_relationships
    assert run_1 != run_2

    assert scalar(
        loader_conn,
        "SELECT status FROM ingestion_runs WHERE run_id = :run_id",
        {"run_id": run_1},
    ) == "partial"
    assert scalar(
        loader_conn,
        "SELECT status FROM ingestion_runs WHERE run_id = :run_id",
        {"run_id": run_2},
    ) == "partial"


def prepare_controlled_batch(tmp_path: Path) -> tuple[Path, Path]:
    raw_csv = tmp_path / "apple_reviews_raw.csv"
    clean_csv = tmp_path / "apple_reviews_clean.csv"
    summary_csv = tmp_path / "cleaning_summary.csv"

    result = run_cleaning(
        CleaningConfig(
            raw_csv_path=str(raw_csv),
            raw_jsonl_fallback_path=str(CONTROLLED_FIXTURE),
            clean_csv_output_path=str(clean_csv),
            summary_output_path=str(summary_csv),
        )
    )

    assert result.raw_count == 50
    assert result.clean_count == 44
    assert result.duplicate_count == 2
    assert result.missing_text_count == 1
    assert result.missing_title_count == 3
    assert result.missing_version_count == 3
    return raw_csv, clean_csv


def run_loading_pipeline(conn, raw_csv: Path, clean_csv: Path) -> tuple[str, dict[str, int]]:
    raw_rows = read_csv(raw_csv)
    clean_rows = read_csv(clean_csv)
    source_id = upsert_source(conn)
    args = SimpleNamespace(
        batch_size=len(raw_rows),
        config_path="config/e2e_test.yaml",
        target_reviews=50,
        per_app=20,
        max_pages=1,
        sleep_seconds=None,
    )
    run_id = create_ingestion_run(
        conn,
        source_id=source_id,
        raw_rows_collected=len(raw_rows),
        args=args,
    )
    stats = new_load_stats()
    load_raw_reviews(
        conn,
        source_id=source_id,
        run_id=run_id,
        rows=raw_rows,
        stats=stats,
    )
    load_cleaned_reviews(
        conn,
        run_id=run_id,
        rows=clean_rows,
        cleaning_version="controlled_clean_v1",
        stats=stats,
    )
    record_cleaning_exclusions(
        conn,
        run_id=run_id,
        clean_rows=clean_rows,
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


def table_counts(conn) -> dict[str, int]:
    return {
        table_name: scalar(conn, f"SELECT COUNT(*) FROM {table_name}")
        for table_name in [
            "sources",
            "app_categories",
            "apps",
            "ingestion_runs",
            "raw_reviews",
            "cleaned_reviews",
            "review_quality_flags",
            "ingestion_errors",
        ]
    }


def relationship_counts(conn) -> dict[str, int]:
    return {
        "orphan_apps": scalar(
            conn,
            """
            SELECT COUNT(*)
            FROM apps a
            LEFT JOIN sources s
                ON a.source_id = s.source_id
            WHERE s.source_id IS NULL
            """,
        ),
        "orphan_raw_reviews": scalar(
            conn,
            """
            SELECT COUNT(*)
            FROM raw_reviews r
            LEFT JOIN apps a
                ON r.app_id = a.app_id
            WHERE a.app_id IS NULL
            """,
        ),
        "orphan_cleaned_reviews": scalar(
            conn,
            """
            SELECT COUNT(*)
            FROM cleaned_reviews c
            LEFT JOIN raw_reviews r
                ON c.raw_review_id = r.raw_review_id
            WHERE r.raw_review_id IS NULL
            """,
        ),
        "orphan_quality_flags": scalar(
            conn,
            """
            SELECT COUNT(*)
            FROM review_quality_flags q
            LEFT JOIN raw_reviews r
                ON q.raw_review_id = r.raw_review_id
            LEFT JOIN cleaned_reviews c
                ON q.cleaned_review_id = c.cleaned_review_id
            WHERE (q.raw_review_id IS NOT NULL AND r.raw_review_id IS NULL)
               OR (q.cleaned_review_id IS NOT NULL AND c.cleaned_review_id IS NULL)
            """,
        ),
        "reviews_without_valid_run": scalar(
            conn,
            """
            SELECT COUNT(*)
            FROM raw_reviews r
            LEFT JOIN ingestion_runs i
                ON r.run_id = i.run_id
            WHERE i.run_id IS NULL
            """,
        ),
    }


def scalar(conn, sql: str, params: dict[str, str] | None = None):
    return conn.execute(text(sql), params or {}).scalar_one()


def normalize_psycopg_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def normalize_sqlalchemy_url(url: str) -> str:
    if url.startswith("postgresql+psycopg://"):
        return url
    return url.replace("postgresql://", "postgresql+psycopg://", 1)
