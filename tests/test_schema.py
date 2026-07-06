from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import errors


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_SQL = ROOT / "db" / "schema.sql"
DEFAULT_DATABASE_URL = (
    "postgresql://appstore_user:appstore_password@localhost:5432/appstore_reviews"
)


@pytest.fixture()
def db_conn():
    database_url = normalize_database_url(
        os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL
    )
    schema_name = f"schema_test_{uuid.uuid4().hex}"

    try:
        conn_context = psycopg.connect(database_url, autocommit=True)
    except psycopg.OperationalError as exc:
        if os.getenv("CI"):
            raise
        pytest.skip(f"PostgreSQL is not reachable for schema tests: {exc}")

    with conn_context as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
            cur.execute(f'CREATE SCHEMA "{schema_name}"')
            cur.execute(f'SET search_path TO "{schema_name}", public')
            cur.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
        try:
            yield conn
        finally:
            with conn.cursor() as cur:
                cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def test_raw_review_rating_must_be_between_one_and_five(db_conn) -> None:
    source_id, app_id, run_id = seed_app_and_run(db_conn)

    with db_conn.cursor() as cur:
        with pytest.raises(errors.CheckViolation):
            cur.execute(
                """
                INSERT INTO raw_reviews (
                    run_id,
                    app_id,
                    external_review_id,
                    country_code,
                    rating,
                    review_text,
                    content_hash,
                    collected_at
                )
                VALUES (%s, %s, 'bad-rating', 'us', 6, 'Too high', 'hash-rating', NOW())
                """,
                (run_id, app_id),
            )

        with pytest.raises(errors.CheckViolation):
            cur.execute(
                """
                INSERT INTO raw_reviews (
                    run_id,
                    app_id,
                    external_review_id,
                    country_code,
                    rating,
                    review_text,
                    content_hash,
                    collected_at
                )
                VALUES (%s, %s, 'low-rating', 'us', 0, 'Too low', 'hash-rating-low', NOW())
                """,
                (run_id, app_id),
            )

    assert source_id > 0


def test_external_review_id_is_unique_per_app_and_country(db_conn) -> None:
    _, app_id, run_id = seed_app_and_run(db_conn)

    insert_raw_review(
        db_conn,
        app_id=app_id,
        run_id=run_id,
        external_review_id="review-1",
        content_hash="hash-1",
    )

    with db_conn.cursor() as cur:
        with pytest.raises(errors.UniqueViolation):
            cur.execute(
                """
                INSERT INTO raw_reviews (
                    run_id,
                    app_id,
                    external_review_id,
                    country_code,
                    rating,
                    review_text,
                    content_hash,
                    collected_at
                )
                VALUES (%s, %s, 'review-1', 'us', 5, 'Same review id', 'hash-2', NOW())
                """,
                (run_id, app_id),
            )


def test_raw_review_requires_existing_app_id(db_conn) -> None:
    source_id, _, run_id = seed_app_and_run(db_conn)

    with db_conn.cursor() as cur:
        with pytest.raises(errors.ForeignKeyViolation):
            cur.execute(
                """
                INSERT INTO raw_reviews (
                    run_id,
                    app_id,
                    external_review_id,
                    country_code,
                    rating,
                    review_text,
                    content_hash,
                    collected_at
                )
                VALUES (%s, 999999, 'missing-app', 'us', 4, 'Missing app', 'hash-3', NOW())
                """,
                (run_id,),
            )

    assert source_id > 0


def test_cleaned_review_requires_existing_raw_review_id(db_conn) -> None:
    seed_app_and_run(db_conn)

    with db_conn.cursor() as cur:
        with pytest.raises(errors.ForeignKeyViolation):
            cur.execute(
                """
                INSERT INTO cleaned_reviews (
                    raw_review_id,
                    cleaning_version,
                    cleaned_text,
                    normalized_rating
                )
                VALUES (999999, 'test-v1', 'Missing raw review', 4)
                """
            )


def test_quality_flags_can_reference_raw_or_cleaned_reviews(db_conn) -> None:
    _, app_id, run_id = seed_app_and_run(db_conn)
    raw_review_id = insert_raw_review(
        db_conn,
        app_id=app_id,
        run_id=run_id,
        external_review_id="review-flag",
        content_hash="hash-flag",
    )
    cleaned_review_id = insert_cleaned_review(db_conn, raw_review_id=raw_review_id)

    with db_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO review_quality_flags (
                raw_review_id,
                flag_type,
                severity,
                field_name,
                flag_description
            )
            VALUES (%s, 'missing_version', 'info', 'version', 'Version is missing')
            """,
            (raw_review_id,),
        )
        cur.execute(
            """
            INSERT INTO review_quality_flags (
                cleaned_review_id,
                flag_type,
                severity,
                field_name,
                flag_description
            )
            VALUES (%s, 'short_text', 'warning', 'cleaned_text', 'Text is short')
            """,
            (cleaned_review_id,),
        )
        cur.execute("SELECT COUNT(*) FROM review_quality_flags")
        assert cur.fetchone()[0] == 2

        with pytest.raises(errors.CheckViolation):
            cur.execute(
                """
                INSERT INTO review_quality_flags (
                    flag_type,
                    severity,
                    field_name,
                    flag_description
                )
                VALUES ('unlinked_flag', 'error', 'review_text', 'No review reference')
                """
            )


def seed_app_and_run(conn) -> tuple[int, int, str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO sources (source_name, source_type, base_url)
            VALUES ('apple_app_store', 'app_store', 'https://itunes.apple.com')
            RETURNING source_id
            """
        )
        source_id = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO app_categories (category_name)
            VALUES ('Productivity')
            RETURNING category_id
            """
        )
        category_id = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO apps (
                source_id,
                external_app_id,
                app_name,
                category_id,
                country_code
            )
            VALUES (%s, '6448311069', 'ChatGPT', %s, 'us')
            RETURNING app_id
            """,
            (source_id, category_id),
        )
        app_id = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO ingestion_runs (source_id, status)
            VALUES (%s, 'running')
            RETURNING run_id
            """,
            (source_id,),
        )
        run_id = cur.fetchone()[0]
    return source_id, app_id, str(run_id)


def insert_raw_review(
    conn,
    *,
    app_id: int,
    run_id: str,
    external_review_id: str,
    content_hash: str,
) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO raw_reviews (
                run_id,
                app_id,
                external_review_id,
                country_code,
                rating,
                review_text,
                content_hash,
                collected_at
            )
            VALUES (%s, %s, %s, 'us', 5, 'Useful app', %s, NOW())
            RETURNING raw_review_id
            """,
            (run_id, app_id, external_review_id, content_hash),
        )
        return cur.fetchone()[0]


def insert_cleaned_review(conn, *, raw_review_id: int) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO cleaned_reviews (
                raw_review_id,
                cleaning_version,
                cleaned_text,
                normalized_rating
            )
            VALUES (%s, 'test-v1', 'Useful app', 5)
            RETURNING cleaned_review_id
            """,
            (raw_review_id,),
        )
        return cur.fetchone()[0]


def normalize_database_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)
