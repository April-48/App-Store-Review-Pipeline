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
DEFAULT_SUMMARY_OUTPUT = Path("outputs/db_load_summary.json")


def main() -> None:
    args = parse_args()
    load_dotenv_if_available()

    database_url = args.database_url or os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL
    engine = create_engine(database_url)

    raw_rows = read_csv(args.raw_csv)
    clean_csv_exists = bool(args.clean_csv and args.clean_csv.exists())
    clean_rows = read_csv(args.clean_csv) if clean_csv_exists else []
    raw_rows, clean_rows = apply_batch_limit(
        raw_rows=raw_rows,
        clean_rows=clean_rows,
        batch_size=args.batch_size,
    )

    with engine.begin() as conn:
        source_id = upsert_source(conn)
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
            cleaning_version=args.cleaning_version,
            stats=stats,
        )
        if clean_csv_exists:
            record_cleaning_exclusions(
                conn,
                run_id=run_id,
                clean_rows=clean_rows,
                stats=stats,
            )
        status = load_status(stats)
        update_ingestion_run(
            conn,
            run_id=run_id,
            status=status,
            rows_inserted=stats["raw_inserted"],
            rows_cleaned=stats["cleaned_inserted"],
            rows_duplicate=stats["raw_duplicate"],
            rows_excluded=(
                stats["raw_duplicate"]
                + stats["raw_excluded"]
                + stats["cleaned_excluded"]
            ),
            rows_failed=stats["raw_failed"] + stats["cleaned_failed"],
            rows_quality_flags=stats["quality_flags"],
        )

    summary = {
        "run_id": run_id,
        "status": status,
        "raw_csv": str(args.raw_csv),
        "clean_csv": str(args.clean_csv) if args.clean_csv else "",
        "batch_size": args.batch_size,
        **stats,
    }
    write_load_summary(args.summary_out, summary)
    print(
        "Loaded reviews into PostgreSQL: "
        f"run_id={run_id} "
        f"status={status} "
        f"raw_inserted={stats['raw_inserted']} "
        f"raw_duplicates={stats['raw_duplicate']} "
        f"raw_failed={stats['raw_failed']} "
        f"cleaned_inserted={stats['cleaned_inserted']} "
        f"cleaned_duplicates={stats['cleaned_duplicate']} "
        f"ingestion_errors={stats['ingestion_errors']} "
        f"summary={args.summary_out}"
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
    parser.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help="Limit raw CSV rows for a controlled database loading test.",
    )
    parser.add_argument(
        "--summary-out",
        type=Path,
        default=DEFAULT_SUMMARY_OUTPUT,
        help="Write a JSON load summary for validation and repeated-run checks.",
    )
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


def apply_batch_limit(
    *,
    raw_rows: list[dict[str, str]],
    clean_rows: list[dict[str, str]],
    batch_size: int | None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    if batch_size is None:
        return raw_rows, clean_rows
    if batch_size < 1:
        raise ValueError("--batch-size must be greater than zero.")

    limited_raw_rows = raw_rows[:batch_size]
    raw_identities = {review_identity(row) for row in limited_raw_rows}
    limited_clean_rows = [
        row for row in clean_rows if review_identity(row) in raw_identities
    ]
    return limited_raw_rows, limited_clean_rows


def review_identity(row: dict[str, str]) -> str:
    review_id = cell(row, "review_id")
    if review_id:
        return "|".join(
            [
                "review_id",
                cell(row, "app_id").lower(),
                normalize_country(cell(row, "country", "us")),
                review_id,
            ]
        )
    return f"content_hash|{compute_content_hash(row)}"


def new_load_stats() -> dict[str, int]:
    return {
        "raw_inserted": 0,
        "raw_duplicate": 0,
        "raw_excluded": 0,
        "raw_failed": 0,
        "cleaned_inserted": 0,
        "cleaned_duplicate": 0,
        "cleaned_upserted": 0,
        "cleaned_excluded": 0,
        "cleaned_failed": 0,
        "quality_flags": 0,
        "ingestion_errors": 0,
    }


def load_status(stats: dict[str, int]) -> str:
    failed = stats["raw_failed"] + stats["cleaned_failed"]
    excluded = stats["raw_excluded"] + stats["cleaned_excluded"]
    return "partial" if failed or excluded else "success"


def write_load_summary(path: Path, summary: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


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
                :trigger_type,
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
            "trigger_type": (
                "controlled_csv_batch"
                if getattr(args, "batch_size", None)
                else "manual_csv_load"
            ),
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
    rows_cleaned: int,
    rows_duplicate: int,
    rows_excluded: int,
    rows_failed: int,
    rows_quality_flags: int,
    error_message: str | None = None,
) -> None:
    conn.execute(
        text(
            """
            UPDATE ingestion_runs
            SET status = :status,
                finished_at = NOW(),
                rows_inserted = :rows_inserted,
                rows_cleaned = :rows_cleaned,
                rows_duplicate = :rows_duplicate,
                rows_excluded = :rows_excluded,
                rows_failed = :rows_failed,
                rows_quality_flags = :rows_quality_flags,
                error_message = :error_message
            WHERE run_id = :run_id
            """
        ),
        {
            "run_id": run_id,
            "status": status,
            "rows_inserted": rows_inserted,
            "rows_cleaned": rows_cleaned,
            "rows_duplicate": rows_duplicate,
            "rows_excluded": rows_excluded,
            "rows_failed": rows_failed,
            "rows_quality_flags": rows_quality_flags,
            "error_message": error_message,
        },
    )


def load_raw_reviews(
    conn: Connection,
    *,
    source_id: int,
    run_id: str,
    rows: list[dict[str, str]],
    stats: dict[str, int],
) -> dict[str, int]:
    for row in rows:
        validation_errors = validate_raw_row(row)
        if validation_errors:
            for error_type, message in validation_errors:
                stats["ingestion_errors"] += record_ingestion_error(
                    conn,
                    run_id=run_id,
                    row=row,
                    pipeline_stage="validation",
                    error_type=error_type,
                    severity="error",
                    error_message=message,
                )
            stats["raw_failed"] += 1
            continue

        try:
            category_id = upsert_category(conn, row.get("category", ""))
            app_id = upsert_app(conn, source_id=source_id, category_id=category_id, row=row)
            inserted_id = insert_raw_review(conn, run_id=run_id, app_id=app_id, row=row)
            stats["quality_flags"] += create_raw_quality_flags(
                conn,
                raw_review_id=inserted_id,
                row=row,
            )
            stats["raw_inserted"] += 1
        except DuplicateReview as exc:
            stats["raw_duplicate"] += 1
            stats["ingestion_errors"] += record_duplicate_review(
                conn,
                run_id=run_id,
                app_id=app_id,
                raw_review_id=exc.raw_review_id,
                row=row,
                duplicate_reason=exc.reason,
            )
        except Exception as exc:
            stats["raw_failed"] += 1
            stats["ingestion_errors"] += record_ingestion_error(
                conn,
                run_id=run_id,
                row=row,
                pipeline_stage="database_insert",
                error_type=type(exc).__name__,
                severity="error",
                error_message=str(exc),
            )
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

    existing = find_raw_review_duplicate(
        conn,
        app_id=app_id,
        country_code=country_code,
        external_review_id=empty_to_none(cell(row, "review_id")),
        content_hash=content_hash,
    )
    if existing is None:
        raise RuntimeError("Raw review insert skipped but existing row was not found.")
    existing_id, reason = existing
    raise DuplicateReview(existing_id, reason)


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


def find_raw_review_duplicate(
    conn: Connection,
    *,
    app_id: int,
    country_code: str,
    external_review_id: str | None,
    content_hash: str,
) -> tuple[int, str] | None:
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
            return int(found), "duplicate_review_id"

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
    if found is not None:
        return int(found), "duplicate_content"
    return None


def load_cleaned_reviews(
    conn: Connection,
    *,
    run_id: str,
    rows: list[dict[str, str]],
    cleaning_version: str,
    stats: dict[str, int],
) -> dict[str, int]:
    for row in rows:
        validation_errors = validate_cleaned_row(row)
        if validation_errors:
            for error_type, message in validation_errors:
                stats["ingestion_errors"] += record_ingestion_error(
                    conn,
                    run_id=run_id,
                    row=row,
                    pipeline_stage="cleaning",
                    error_type=error_type,
                    severity="error",
                    error_message=message,
                )
            stats["cleaned_failed"] += 1
            continue

        try:
            app_id = lookup_app_id(conn, row)
            if app_id is None:
                stats["cleaned_excluded"] += 1
                stats["ingestion_errors"] += record_ingestion_error(
                    conn,
                    run_id=run_id,
                    row=row,
                    pipeline_stage="cleaning",
                    error_type="missing_raw_app",
                    severity="warning",
                    error_message="Cleaned review could not be linked to an app row.",
                )
                continue
            raw_review_id = find_raw_review_id(
                conn,
                app_id=app_id,
                country_code=normalize_country(cell(row, "country", "us")),
                external_review_id=empty_to_none(cell(row, "review_id")),
                content_hash=compute_content_hash(row),
            )
            if raw_review_id is None:
                stats["cleaned_excluded"] += 1
                stats["ingestion_errors"] += record_ingestion_error(
                    conn,
                    run_id=run_id,
                    app_id=app_id,
                    row=row,
                    pipeline_stage="cleaning",
                    error_type="missing_raw_review",
                    severity="warning",
                    error_message="Cleaned review could not be linked to a raw review row.",
                )
                continue
            cleaned_id, inserted = insert_cleaned_review(
                conn,
                raw_review_id=raw_review_id,
                row=row,
                cleaning_version=cleaning_version,
            )
            if inserted:
                stats["quality_flags"] += create_cleaned_quality_flags(
                    conn,
                    cleaned_review_id=cleaned_id,
                    row=row,
                )
                stats["cleaned_inserted"] += 1
                stats["cleaned_upserted"] += 1
            else:
                stats["cleaned_duplicate"] += 1
        except Exception as exc:
            stats["cleaned_failed"] += 1
            stats["ingestion_errors"] += record_ingestion_error(
                conn,
                run_id=run_id,
                row=row,
                pipeline_stage="cleaning",
                error_type=type(exc).__name__,
                severity="error",
                error_message=str(exc),
            )
    return stats


def record_cleaning_exclusions(
    conn: Connection,
    *,
    run_id: str,
    clean_rows: list[dict[str, str]],
    stats: dict[str, int],
) -> int:
    clean_identities = {review_identity(row) for row in clean_rows}
    result = conn.execute(
        text(
            """
            SELECT raw_review_id, app_id, raw_payload
            FROM raw_reviews
            WHERE run_id = :run_id
            ORDER BY raw_review_id
            """
        ),
        {"run_id": run_id},
    )

    recorded = 0
    for raw_review_id, app_id, raw_payload in result:
        row = decode_raw_payload(raw_payload)
        if review_identity(row) in clean_identities:
            continue
        stats["cleaned_excluded"] += 1
        stats["ingestion_errors"] += record_ingestion_error(
            conn,
            run_id=run_id,
            app_id=int(app_id),
            raw_review_id=int(raw_review_id),
            row=row,
            pipeline_stage="cleaning",
            error_type="excluded_from_clean_output",
            severity="warning",
            error_message=(
                "Raw review was preserved but did not appear in the cleaned output."
            ),
        )
        recorded += 1
    return recorded


def decode_raw_payload(raw_payload: Any) -> dict[str, str]:
    if isinstance(raw_payload, dict):
        return {
            str(key): "" if value is None else str(value)
            for key, value in raw_payload.items()
        }
    if isinstance(raw_payload, str):
        decoded = json.loads(raw_payload)
        if isinstance(decoded, dict):
            return {
                str(key): "" if value is None else str(value)
                for key, value in decoded.items()
            }
    raise ValueError("raw_payload must decode to a JSON object.")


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


def insert_cleaned_review(
    conn: Connection,
    *,
    raw_review_id: int,
    row: dict[str, str],
    cleaning_version: str,
) -> tuple[int, bool]:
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
            ON CONFLICT (raw_review_id, cleaning_version) DO NOTHING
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
    inserted_id = result.scalar_one_or_none()
    if inserted_id is not None:
        return int(inserted_id), True

    existing_id = find_cleaned_review_id(
        conn,
        raw_review_id=raw_review_id,
        cleaning_version=cleaning_version,
    )
    if existing_id is None:
        raise RuntimeError("Cleaned review insert skipped but existing row was not found.")
    return existing_id, False


def find_cleaned_review_id(
    conn: Connection,
    *,
    raw_review_id: int,
    cleaning_version: str,
) -> int | None:
    result = conn.execute(
        text(
            """
            SELECT cleaned_review_id
            FROM cleaned_reviews
            WHERE raw_review_id = :raw_review_id
              AND cleaning_version = :cleaning_version
            """
        ),
        {
            "raw_review_id": raw_review_id,
            "cleaning_version": cleaning_version,
        },
    )
    found = result.scalar_one_or_none()
    return int(found) if found is not None else None


def create_raw_quality_flags(
    conn: Connection,
    *,
    raw_review_id: int,
    row: dict[str, str],
) -> int:
    created = 0
    if not cell(row, "title"):
        created += insert_quality_flag(
            conn,
            raw_review_id=raw_review_id,
            flag_type="missing_title",
            severity="info",
            field_name="title",
            description="Review title is missing.",
        )
    if not cell(row, "version"):
        created += insert_quality_flag(
            conn,
            raw_review_id=raw_review_id,
            flag_type="missing_version",
            severity="info",
            field_name="version",
            description="App version is missing.",
        )
    if not cell(row, "review_text"):
        created += insert_quality_flag(
            conn,
            raw_review_id=raw_review_id,
            flag_type="missing_review_text",
            severity="error",
            field_name="review_text",
            description="Review text is missing.",
        )
    if parse_int(cell(row, "rating")) is None:
        created += insert_quality_flag(
            conn,
            raw_review_id=raw_review_id,
            flag_type="missing_rating",
            severity="error",
            field_name="rating",
            description="Review rating is missing or not numeric.",
        )
    if parse_datetime(cell(row, "review_date")) is None:
        created += insert_quality_flag(
            conn,
            raw_review_id=raw_review_id,
            flag_type="missing_review_date",
            severity="warning",
            field_name="review_date",
            description="Review timestamp is missing or could not be parsed.",
        )
    return created


def create_cleaned_quality_flags(
    conn: Connection,
    *,
    cleaned_review_id: int,
    row: dict[str, str],
) -> int:
    created = 0
    review_text = cell(row, "review_text")
    if review_text and len(review_text.split()) < 3:
        created += insert_quality_flag(
            conn,
            cleaned_review_id=cleaned_review_id,
            flag_type="short_text",
            severity="warning",
            field_name="cleaned_text",
            description="Cleaned review text has fewer than three words.",
        )
    return created


def insert_quality_flag(
    conn: Connection,
    *,
    flag_type: str,
    severity: str,
    field_name: str,
    description: str,
    raw_review_id: int | None = None,
    cleaned_review_id: int | None = None,
) -> int:
    result = conn.execute(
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
            ON CONFLICT DO NOTHING
            RETURNING flag_id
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
    return 1 if result.scalar_one_or_none() is not None else 0


def validate_raw_row(row: dict[str, str]) -> list[tuple[str, str]]:
    errors: list[tuple[str, str]] = []
    if not cell(row, "app_id"):
        errors.append(("missing_app_id", "Raw review is missing required app_id."))

    rating = parse_int(cell(row, "rating"))
    if rating is not None and not 1 <= rating <= 5:
        errors.append(("invalid_rating", "Raw review rating must be between 1 and 5."))

    country = normalize_country(cell(row, "country", "us"))
    if len(country) != 2:
        errors.append(("invalid_country", "Country code must normalize to two characters."))
    return errors


def validate_cleaned_row(row: dict[str, str]) -> list[tuple[str, str]]:
    errors: list[tuple[str, str]] = []
    if not cell(row, "app_id"):
        errors.append(("missing_app_id", "Cleaned review is missing required app_id."))
    if not cell(row, "review_text"):
        errors.append(("missing_cleaned_text", "Cleaned review text is empty."))

    rating = parse_int(cell(row, "rating"))
    if rating is not None and not 1 <= rating <= 5:
        errors.append(("invalid_rating", "Cleaned review rating must be between 1 and 5."))
    return errors


def record_duplicate_review(
    conn: Connection,
    *,
    run_id: str,
    app_id: int,
    raw_review_id: int,
    row: dict[str, str],
    duplicate_reason: str,
) -> int:
    return record_ingestion_error(
        conn,
        run_id=run_id,
        app_id=app_id,
        raw_review_id=raw_review_id,
        row=row,
        pipeline_stage="deduplication",
        error_type=duplicate_reason,
        severity="info",
        error_message="Review already exists in raw_reviews and was excluded from insert.",
    )


def record_ingestion_error(
    conn: Connection,
    *,
    run_id: str,
    row: dict[str, str],
    pipeline_stage: str,
    error_type: str,
    severity: str,
    error_message: str,
    app_id: int | None = None,
    raw_review_id: int | None = None,
) -> int:
    result = conn.execute(
        text(
            """
            INSERT INTO ingestion_errors (
                run_id,
                app_id,
                raw_review_id,
                external_review_id,
                pipeline_stage,
                error_type,
                severity,
                error_message,
                raw_payload
            )
            VALUES (
                :run_id,
                :app_id,
                :raw_review_id,
                :external_review_id,
                :pipeline_stage,
                :error_type,
                :severity,
                :error_message,
                CAST(:raw_payload AS JSONB)
            )
            RETURNING error_id
            """
        ),
        {
            "run_id": run_id,
            "app_id": app_id,
            "raw_review_id": raw_review_id,
            "external_review_id": empty_to_none(cell(row, "review_id")),
            "pipeline_stage": pipeline_stage,
            "error_type": error_type,
            "severity": severity,
            "error_message": error_message,
            "raw_payload": json.dumps(row, ensure_ascii=False),
        },
    )
    return 1 if result.scalar_one_or_none() is not None else 0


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

    def __init__(self, raw_review_id: int, reason: str) -> None:
        super().__init__(f"Raw review already exists: {raw_review_id}")
        self.raw_review_id = raw_review_id
        self.reason = reason


if __name__ == "__main__":
    main()
