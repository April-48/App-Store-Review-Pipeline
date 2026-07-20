# Database Schema Design

## Goal

The goal of this schema is to move the Apple App Store review pipeline from file-based CSV storage toward a SQL-based storage layer. The database should make the data easier to trace, clean, validate, and use for downstream analysis or modeling.

## Design Principles

1. Keep raw data immutable.
2. Separate raw review records from cleaned review records.
3. Track each ingestion run.
4. Store app and source metadata separately.
5. Enforce deduplication at the database level.
6. Keep data quality issues visible through quality flags.
7. Keep the schema extensible for future sources and modeling outputs.

## Table Relationships

- One `source` can have many `apps`.
- One `source` can have many `ingestion_runs`.
- One `app` can have many `raw_reviews`.
- One `ingestion_run` can collect many `raw_reviews`.
- One `raw_review` can produce one or more `cleaned_reviews`.
- One `raw_review` or `cleaned_review` can have multiple `review_quality_flags`.
- One `ingestion_run` can have many `ingestion_errors` for failed, duplicate, missing, or excluded rows.

## Tables

### sources

Stores metadata about the data source. The current source is Apple App Store, but this table allows the pipeline to support more sources later.

### app_categories

Stores normalized app category names such as Productivity, Social, Shopping, Finance, and Entertainment.

### apps

Stores app-level metadata. The table uses an internal `app_id` as the primary key and stores the Apple App Store app ID as `external_app_id`.

The unique key on `source_id`, `external_app_id`, and `country_code` prevents the same app from being created more than once for the same source and country.

### ingestion_runs

Tracks each collection run. This makes the pipeline traceable because each review can be linked back to the run that collected it.

Run metadata includes the trigger type, config path or hash, git commit SHA, collection limits, row counts, status, and error message. This allows later debugging when a dataset changes between runs.

The integration loader also records counters for inserted raw rows, cleaned rows, duplicate rows, excluded rows, failed rows, and generated quality flags. These counters make repeated collection/loading tests easier to audit.

### raw_reviews

Stores immutable raw review records. These records should not be overwritten by cleaning logic.

The table keeps source payload fields such as title, review text, rating, review date, version, user name, source URL, raw payload, collection time, and the ingestion run that collected the record.

### cleaned_reviews

Stores cleaned and normalized review text. The `cleaning_version` field allows the pipeline to support multiple versions of cleaning logic over time.

The table also stores normalized rating, normalized version, text length, word count, language code, duplicate status, and validity status.

### review_quality_flags

Stores data quality issues such as missing title, very short text, invalid rating, duplicate content, or missing version.

Flags can be attached to a raw review or a cleaned review. The schema requires at least one of those references so flags remain traceable.

Quality flags are deduplicated per review, flag type, and field name, so repeated database loads do not create repeated flag rows for the same issue.

### ingestion_errors

Stores records that could not be inserted normally or were intentionally excluded. This includes validation failures, duplicate review IDs, duplicate content hashes, cleaned rows that cannot be linked back to raw rows, and unexpected database insert failures.

Each error is tied to an `ingestion_run` and may also reference an app or raw review. The table keeps the external review ID, pipeline stage, error type, severity, error message, and raw payload so failed or excluded records remain visible after the batch completes.

## Deduplication Logic

The schema uses two levels of deduplication.

First, if an external review ID exists, the combination of `app_id`, `country_code`, and `external_review_id` must be unique. This handles the normal case where Apple provides a stable review identifier.

Second, the schema stores a `content_hash` for each raw review. This hash is based on app, country, review text, rating, and review date. It prevents duplicate inserts when review IDs are missing or unstable.

The deduplication rules are implemented as database-level unique indexes so recurring ingestion is safer even if application code retries or runs more than once.

During loading, duplicate rows are handled idempotently with `ON CONFLICT DO NOTHING`. The loader then looks up the existing raw review and writes a diagnostic row to `ingestion_errors` with either `duplicate_review_id` or `duplicate_content`.

## Apple App Store Integration Flow

The database integration connects the existing Apple App Store collection and cleaning workflow to PostgreSQL:

```text
Apple App Store API / RSS
        -> raw JSONL and CSV snapshot
        -> Python cleaning and validation
        -> PostgreSQL source/app metadata
        -> ingestion run tracking
        -> raw review insert
        -> cleaned review insert or skip
        -> quality flags and ingestion errors
        -> JSON load summary
```

The recommended first test is a controlled batch:

```bash
python -m appstore_pipeline.db.load_reviews \
  --raw-csv data/raw/apple_reviews_raw.csv \
  --clean-csv data/processed/apple_reviews_clean.csv \
  --batch-size 100
```

After the controlled batch succeeds, run the same command again. The second run
should create a new `ingestion_runs` record, count existing reviews as
duplicates, avoid increasing `raw_reviews`, avoid increasing `cleaned_reviews`,
and preserve existing table relationships.

## Design Trade-offs

This schema is more complex than one flat CSV-style review table. However, it provides stronger traceability and makes the pipeline easier to extend.

Raw and cleaned reviews are stored separately. This uses more storage, but it keeps the original collected data auditable.

Deduplication is enforced with database-level unique indexes instead of only relying on Python code. This makes recurring ingestion safer.

The loader records duplicate rows in `ingestion_errors` even though duplicates are expected during repeated ingestion. This adds some diagnostic volume, but it gives each run a clear audit trail.

The schema starts with direct SQL instead of a migration framework. That keeps the first design review easy to read. A future phase can introduce Alembic once the schema begins evolving across versions.

## Future Extensions

Possible future tables include:

- `review_features` for sentiment, topic labels, embeddings, or model outputs.
- `app_daily_metrics` for app-level rating and review volume trends.
- `collection_targets` for scheduled recurring ingestion.
- `schema_migrations` or Alembic-managed migration history once the storage layer is deployed.
