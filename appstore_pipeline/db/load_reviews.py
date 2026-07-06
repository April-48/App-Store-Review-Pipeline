"""Load existing review CSV outputs into the PostgreSQL storage schema."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection


DEFAULT_DATABASE_URL = (
    "postgresql+psycopg://appstore_user:appstore_password@localhost:5432/appstore_reviews"
)
DEFAULT_CLEANING_VERSION = "csv_clean_v1"


def main() -> None:
    args = parse_args()
    load_dotenv_if_available()

    database_url = args.database_url or os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL
    engine = create_engine(database_url)

    raw_rows = read_csv(args.raw_csv)
    clean_rows = read_csv(args.clean_csv) if args.clean_csv and args.clean_csv.exists() else []

    with engine.begin() as conn:
        source_id = upsert_source(conn)
        run_id = create_ingestion_run(
            conn,
            source_id=source_id,
            raw_rows_collected=len(raw_rows),
            args=args,
        )
        stats = load_raw_reviews(conn, source_id=source_id, run_id=run_id, rows=raw_rows)
        cleaned_count = load_cleaned_reviews(
            conn,
            rows=clean_rows,
            cleaning_version=args.cleaning_version,
        )
        update_ingestion_run(
            conn,
            run_id=run_id,
            status="success",
            rows_inserted=stats["inserted"],
            rows_duplicate=stats["duplicate"],
            rows_failed=stats["failed"],
        )

    print(
        "Loaded reviews into PostgreSQL: "
        f"raw_inserted={stats['inserted']} "
        f"raw_duplicates={stats['duplicate']} "
        f"raw_failed={stats['failed']} "
        f"cleaned_upserted={cleaned_count}"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-csv", type=Path, default=Path("data/raw/apple_reviews_raw.csv"))
    parser.add_argument(
        "--clean-csv",
        type=Path,
        default=Path("data/processed/apple_reviews_clean.csv"),
    )
    parser.add_argument("--database-url", default="")
    parser.add_argument("--cleaning-version", default=DEFAULT_CLEANING_VERSION)
    parser.add_argument("--config-path", default="config/apps.yaml")
    parser.add_argument("--target-reviews", type=int, default=None)
    parser.add_argument("--per-app", type=int, default=None)
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument("--sleep-seconds", type=float, default=None)
    return parser.parse_args()


def load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv
    except ModuleNotFoundError:
        return
    load_dotenv()


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"CSV input not found: {path}")
    with path.open(newline="", encoding="utf-8") as f:
        return [dict(row) for row in csv.DictReader(f)]


def upsert_source(conn: Connection) -> int:
    result = conn.execute(
        text(
            """
            INSERT INTO sources (source_name, source_type, base_url)
            VALUES (:source_name, :source_type, :base_url)
            ON CONFLICT (source_name) DO UPDATE
            SET source_type = EXCLUDED.source_type,
                base_url = EXCLUDED.base_url
            RETURNING source_id
            """
        ),
        {
            "source_name": "apple_app_store",
            "source_type": "app_store",
            "base_url": "https://itunes.apple.com",
        },
    )
    return int(result.scalar_one())


def create_ingestion_run(
    conn: Connection,
    *,
    source_id: int,
    raw_rows_collected: int,
    args: argparse.Namespace,
) -> str:
    result = conn.execute(
        text(
            """
            INSERT INTO ingestion_runs (
                source_id,
                status,
                trigger_type,
                config_path,
                target_reviews,
                per_app,
                max_pages,
                sleep_seconds,
                raw_rows_collected
            )
            VALUES (
                :source_id,
                'running',
                'manual_csv_load',
                :config_path,
                :target_reviews,
                :per_app,
                :max_pages,
                :sleep_seconds,
                :raw_rows_collected
            )
            RETURNING run_id
            """
        ),
        {
            "source_id": source_id,
            "config_path": args.config_path,
            "target_reviews": args.target_reviews,
            "per_app": args.per_app,
            "max_pages": args.max_pages,
            "sleep_seconds": args.sleep_seconds,
            "raw_rows_collected": raw_rows_collected,
        },
    )
    return str(result.scalar_one())


def update_ingestion_run(
    conn: Connection,
    *,
    run_id: str,
    status: str,
    rows_inserted: int,
    rows_duplicate: int,
    rows_failed: int,
    error_message: str | None = None,
) -> None:
    conn.execute(
        text(
            """
            UPDATE ingestion_runs
            SET status = :status,
                finished_at = NOW(),
                rows_inserted = :rows_inserted,
                rows_duplicate = :rows_duplicate,
                rows_failed = :rows_failed,
                error_message = :error_message
            WHERE run_id = :run_id
            """
        ),
        {
            "run_id": run_id,
            "status": status,
            "rows_inserted": rows_inserted,
            "rows_duplicate": rows_duplicate,
            "rows_failed": rows_failed,
            "error_message": error_message,
        },
    )


def load_raw_reviews(
    conn: Connection,
    *,
    source_id: int,
    run_id: str,
    rows: list[dict[str, str]],
) -> dict[str, int]:
    stats = {"inserted": 0, "duplicate": 0, "failed": 0}
    for row in rows:
        try:
            category_id = upsert_category(conn, row.get("category", ""))
            app_id = upsert_app(conn, source_id=source_id, category_id=category_id, row=row)
            inserted_id = insert_raw_review(conn, run_id=run_id, app_id=app_id, row=row)
            create_raw_quality_flags(conn, raw_review_id=inserted_id, row=row)
            stats["inserted"] += 1
        except DuplicateReview:
            stats["duplicate"] += 1
        except Exception:
            stats["failed"] += 1
            raise
    return stats


def upsert_category(conn: Connection, category_name: str) -> int | None:
    normalized = str(category_name or "").strip()
    if not normalized:
        return None
    result = conn.execute(
        text(
            """
            INSERT INTO app_categories (category_name)
            VALUES (:category_name)
            ON CONFLICT (category_name) DO UPDATE
            SET category_name = EXCLUDED.category_name
            RETURNING category_id
            """
        ),
        {"category_name": normalized},
    )
    return int(result.scalar_one())


def upsert_app(
    conn: Connection,
    *,
    source_id: int,
    category_id: int | None,
    row: dict[str, str],
) -> int:
    country_code = normalize_country(cell(row, "country", "us"))
    external_app_id = require_text(row, "app_id")
    app_name = cell(row, "app_name") or external_app_id
    result = conn.execute(
        text(
            """
            INSERT INTO apps (
                source_id,
                external_app_id,
                app_name,
                category_id,
                country_code,
                app_url,
                last_seen_at
            )
            VALUES (
                :source_id,
                :external_app_id,
                :app_name,
                :category_id,
                :country_code,
                :app_url,
                NOW()
            )
            ON CONFLICT (source_id, external_app_id, country_code) DO UPDATE
            SET app_name = EXCLUDED.app_name,
                category_id = COALESCE(EXCLUDED.category_id, apps.category_id),
                app_url = COALESCE(EXCLUDED.app_url, apps.app_url),
                last_seen_at = NOW(),
                updated_at = NOW()
            RETURNING app_id
            """
        ),
        {
            "source_id": source_id,
            "external_app_id": external_app_id,
            "app_name": app_name,
            "category_id": category_id,
            "country_code": country_code,
            "app_url": app_url(external_app_id, country_code),
        },
    )
    return int(result.scalar_one())


def insert_raw_review(
    conn: Connection,
    *,
    run_id: str,
    app_id: int,
    row: dict[str, str],
) -> int:
    country_code = normalize_country(cell(row, "country", "us"))
    content_hash = compute_content_hash(row)
    result = conn.execute(
        text(
            """
            INSERT INTO raw_reviews (
                run_id,
                app_id,
                external_review_id,
                country_code,
                rating,
                title,
                review_text,
                review_date,
                app_version,
                user_name,
                source_url,
                raw_payload,
                content_hash,
                collected_at
            )
            VALUES (
                :run_id,
                :app_id,
                :external_review_id,
                :country_code,
                :rating,
                :title,
                :review_text,
                :review_date,
                :app_version,
                :user_name,
                :source_url,
                CAST(:raw_payload AS JSONB),
                :content_hash,
                :collected_at
            )
            ON CONFLICT DO NOTHING
            RETURNING raw_review_id
            """
        ),
        raw_review_params(
            run_id=run_id,
            app_id=app_id,
            country_code=country_code,
            content_hash=content_hash,
            row=row,
        ),
    )
    inserted_id = result.scalar_one_or_none()
    if inserted_id is not None:
        return int(inserted_id)

    existing_id = find_raw_review_id(
        conn,
        app_id=app_id,
        country_code=country_code,
        external_review_id=empty_to_none(cell(row, "review_id")),
        content_hash=content_hash,
    )
    if existing_id is None:
        raise RuntimeError("Raw review insert skipped but existing row was not found.")
    raise DuplicateReview(existing_id)


def raw_review_params(
    *,
    run_id: str,
    app_id: int,
    country_code: str,
    content_hash: str,
    row: dict[str, str],
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "app_id": app_id,
        "external_review_id": empty_to_none(cell(row, "review_id")),
        "country_code": country_code,
        "rating": parse_int(cell(row, "rating")),
        "title": empty_to_none(cell(row, "title")),
        "review_text": empty_to_none(cell(row, "review_text")),
        "review_date": parse_datetime(cell(row, "review_date")),
        "app_version": empty_to_none(cell(row, "version")),
        "user_name": empty_to_none(cell(row, "user_name")),
        "source_url": empty_to_none(cell(row, "source_url")),
        "raw_payload": json.dumps(row, ensure_ascii=False),
        "content_hash": content_hash,
        "collected_at": parse_datetime(cell(row, "collected_at"))
        or datetime.now(timezone.utc),
    }


def find_raw_review_id(
    conn: Connection,
    *,
    app_id: int,
    country_code: str,
    external_review_id: str | None,
    content_hash: str,
) -> int | None:
    if external_review_id:
        result = conn.execute(
            text(
                """
                SELECT raw_review_id
                FROM raw_reviews
                WHERE app_id = :app_id
                  AND country_code = :country_code
                  AND external_review_id = :external_review_id
                """
            ),
            {
                "app_id": app_id,
                "country_code": country_code,
                "external_review_id": external_review_id,
            },
        )
        found = result.scalar_one_or_none()
        if found is not None:
            return int(found)

    result = conn.execute(
        text(
            """
            SELECT raw_review_id
            FROM raw_reviews
            WHERE app_id = :app_id
              AND country_code = :country_code
              AND content_hash = :content_hash
            """
        ),
        {
            "app_id": app_id,
            "country_code": country_code,
            "content_hash": content_hash,
        },
    )
    found = result.scalar_one_or_none()
    return int(found) if found is not None else None


def load_cleaned_reviews(
    conn: Connection,
    *,
    rows: list[dict[str, str]],
    cleaning_version: str,
) -> int:
    upserted = 0
    for row in rows:
        app_id = lookup_app_id(conn, row)
        if app_id is None:
            continue
        raw_review_id = find_raw_review_id(
            conn,
            app_id=app_id,
            country_code=normalize_country(cell(row, "country", "us")),
            external_review_id=empty_to_none(cell(row, "review_id")),
            content_hash=compute_content_hash(row),
        )
        if raw_review_id is None:
            continue
        cleaned_id = upsert_cleaned_review(
            conn,
            raw_review_id=raw_review_id,
            row=row,
            cleaning_version=cleaning_version,
        )
        create_cleaned_quality_flags(conn, cleaned_review_id=cleaned_id, row=row)
        upserted += 1
    return upserted


def lookup_app_id(conn: Connection, row: dict[str, str]) -> int | None:
    result = conn.execute(
        text(
            """
            SELECT app_id
            FROM apps
            WHERE external_app_id = :external_app_id
              AND country_code = :country_code
            ORDER BY app_id
            LIMIT 1
            """
        ),
        {
            "external_app_id": require_text(row, "app_id"),
            "country_code": normalize_country(cell(row, "country", "us")),
        },
    )
    found = result.scalar_one_or_none()
    return int(found) if found is not None else None


def upsert_cleaned_review(
    conn: Connection,
    *,
    raw_review_id: int,
    row: dict[str, str],
    cleaning_version: str,
) -> int:
    cleaned_text = cell(row, "review_text")
    result = conn.execute(
        text(
            """
            INSERT INTO cleaned_reviews (
                raw_review_id,
                cleaning_version,
                cleaned_title,
                cleaned_text,
                normalized_review_date,
                normalized_rating,
                normalized_version,
                text_length,
                word_count,
                is_valid
            )
            VALUES (
                :raw_review_id,
                :cleaning_version,
                :cleaned_title,
                :cleaned_text,
                :normalized_review_date,
                :normalized_rating,
                :normalized_version,
                :text_length,
                :word_count,
                :is_valid
            )
            ON CONFLICT (raw_review_id, cleaning_version) DO UPDATE
            SET cleaned_title = EXCLUDED.cleaned_title,
                cleaned_text = EXCLUDED.cleaned_text,
                normalized_review_date = EXCLUDED.normalized_review_date,
                normalized_rating = EXCLUDED.normalized_rating,
                normalized_version = EXCLUDED.normalized_version,
                text_length = EXCLUDED.text_length,
                word_count = EXCLUDED.word_count,
                is_valid = EXCLUDED.is_valid,
                cleaned_at = NOW()
            RETURNING cleaned_review_id
            """
        ),
        {
            "raw_review_id": raw_review_id,
            "cleaning_version": cleaning_version,
            "cleaned_title": empty_to_none(cell(row, "title")),
            "cleaned_text": cleaned_text,
            "normalized_review_date": parse_datetime(cell(row, "review_date")),
            "normalized_rating": parse_int(cell(row, "rating")),
            "normalized_version": empty_to_none(cell(row, "version")),
            "text_length": len(cleaned_text),
            "word_count": len(cleaned_text.split()),
            "is_valid": bool(cleaned_text),
        },
    )
    return int(result.scalar_one())


def create_raw_quality_flags(
    conn: Connection,
    *,
    raw_review_id: int,
    row: dict[str, str],
) -> None:
    if not cell(row, "title"):
        insert_quality_flag(
            conn,
            raw_review_id=raw_review_id,
            flag_type="missing_title",
            severity="info",
            field_name="title",
            description="Review title is missing.",
        )
    if not cell(row, "version"):
        insert_quality_flag(
            conn,
            raw_review_id=raw_review_id,
            flag_type="missing_version",
            severity="info",
            field_name="version",
            description="App version is missing.",
        )


def create_cleaned_quality_flags(
    conn: Connection,
    *,
    cleaned_review_id: int,
    row: dict[str, str],
) -> None:
    review_text = cell(row, "review_text")
    if review_text and len(review_text.split()) < 3:
        insert_quality_flag(
            conn,
            cleaned_review_id=cleaned_review_id,
            flag_type="short_text",
            severity="warning",
            field_name="cleaned_text",
            description="Cleaned review text has fewer than three words.",
        )


def insert_quality_flag(
    conn: Connection,
    *,
    flag_type: str,
    severity: str,
    field_name: str,
    description: str,
    raw_review_id: int | None = None,
    cleaned_review_id: int | None = None,
) -> None:
    conn.execute(
        text(
            """
            INSERT INTO review_quality_flags (
                raw_review_id,
                cleaned_review_id,
                flag_type,
                severity,
                field_name,
                flag_description
            )
            VALUES (
                :raw_review_id,
                :cleaned_review_id,
                :flag_type,
                :severity,
                :field_name,
                :flag_description
            )
            """
        ),
        {
            "raw_review_id": raw_review_id,
            "cleaned_review_id": cleaned_review_id,
            "flag_type": flag_type,
            "severity": severity,
            "field_name": field_name,
            "flag_description": description,
        },
    )


def compute_content_hash(row: dict[str, str]) -> str:
    parts = [
        cell(row, "app_id").lower(),
        normalize_country(cell(row, "country", "us")),
        " ".join(cell(row, "review_text").lower().split()),
        str(parse_int(cell(row, "rating")) or ""),
        normalize_datetime_for_hash(cell(row, "review_date")),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def normalize_datetime_for_hash(value: str) -> str:
    parsed = parse_datetime(value)
    if parsed is None:
        return ""
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = str(value).strip()
    if not normalized:
        return None
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def parse_int(value: str | None) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(float(str(value).strip()))
    except ValueError:
        return None


def empty_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = str(value).strip()
    return stripped or None


def normalize_country(value: str | None) -> str:
    country = str(value or "us").strip().lower()
    return country[:2] or "us"


def app_url(external_app_id: str, country_code: str) -> str:
    return f"https://apps.apple.com/{country_code}/app/id{external_app_id}"


def require_text(row: dict[str, str], column: str) -> str:
    value = cell(row, column)
    if not value:
        raise ValueError(f"Required CSV column is blank: {column}")
    return value


def cell(row: dict[str, str], column: str, default: str = "") -> str:
    return str(row.get(column, default) or default).strip()


class DuplicateReview(Exception):
    """Raised when a raw review already exists in the database."""

    def __init__(self, raw_review_id: int) -> None:
        super().__init__(f"Raw review already exists: {raw_review_id}")
        self.raw_review_id = raw_review_id


if __name__ == "__main__":
    main()
