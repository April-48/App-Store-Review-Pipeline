# Database Setup

This folder contains the initial SQL schema design for the Apple App Store review pipeline.

## Local Setup

Start PostgreSQL:

```bash
docker compose up -d
```

Apply the schema:

```bash
psql \
  postgresql://appstore_user:appstore_password@localhost:5432/appstore_reviews \
  -f db/schema.sql
```

Check the tables:

```bash
psql postgresql://appstore_user:appstore_password@localhost:5432/appstore_reviews -c "\dt"
```

## Main Tables

- `sources`: stores data source metadata.
- `app_categories`: stores app category names.
- `apps`: stores app-level metadata.
- `ingestion_runs`: tracks each collection run.
- `raw_reviews`: stores immutable raw review records.
- `cleaned_reviews`: stores cleaned and normalized review records.
- `review_quality_flags`: stores data quality issues and validation flags.
- `ingestion_errors`: stores failed, duplicate, missing, or excluded records.

## Loading CSV Outputs into PostgreSQL

After applying the schema, load the current pipeline outputs into PostgreSQL:

```bash
python -m appstore_pipeline.db.load_reviews \
  --raw-csv data/raw/apple_reviews_raw.csv \
  --clean-csv data/processed/apple_reviews_clean.csv
```

Start with a controlled batch when testing the Apple App Store ingestion workflow:

```bash
python -m appstore_pipeline.db.load_reviews \
  --raw-csv data/raw/apple_reviews_raw.csv \
  --clean-csv data/processed/apple_reviews_clean.csv \
  --batch-size 100 \
  --summary-out outputs/db_load_summary.json
```

The loader reads `DATABASE_URL` from the environment. Copy `.env.example` to `.env` for local development.

## Incremental Automation

`scripts/pull_incremental.sh` includes the PostgreSQL loading step after cleaning:

```text
append collection -> cleaning -> PostgreSQL load -> EDA/report generation
```

By default, the script loads `data/raw/apple_reviews_raw.csv` and
`data/processed/apple_reviews_clean.csv` into PostgreSQL on every incremental run.
Set `DB_LOAD_ENABLED=0` for a file-only run, or set `DB_BATCH_SIZE=100` to limit the
database load during a controlled scheduled test.

## Database Integration Behavior

The loader now performs the database-backed ingestion step after collection and cleaning:

- upserts Apple App Store source metadata
- upserts app and category metadata
- creates an `ingestion_runs` row for each load
- inserts immutable raw reviews into `raw_reviews`
- inserts newly seen cleaned reviews into `cleaned_reviews`
- skips cleaned reviews that already exist for the same raw review and cleaning version
- writes record-level quality flags into `review_quality_flags`
- records duplicate, missing, excluded, and failed rows in `ingestion_errors`
- writes a JSON load summary under `outputs/db_load_summary.json`

Repeated loads are idempotent. Duplicate Apple review IDs are detected through
`UNIQUE(app_id, country_code, external_review_id)`, and repeated content is detected
through `UNIQUE(app_id, country_code, content_hash)`. Duplicate rows are excluded from
new raw inserts and recorded in `ingestion_errors`.

Useful verification queries:

```sql
SELECT status, raw_rows_collected, rows_inserted, rows_cleaned,
       rows_duplicate, rows_excluded, rows_failed, rows_quality_flags
FROM ingestion_runs
ORDER BY started_at DESC
LIMIT 5;

SELECT pipeline_stage, error_type, severity, COUNT(*)
FROM ingestion_errors
GROUP BY pipeline_stage, error_type, severity
ORDER BY COUNT(*) DESC;

SELECT COUNT(*) AS raw_reviews FROM raw_reviews;
SELECT COUNT(*) AS cleaned_reviews FROM cleaned_reviews;
```

## Controlled E2E Verification

The repository includes a fixed 50-record controlled fixture for repeatable
PostgreSQL integration checks:

```bash
python scripts/clean_reviews.py \
  --raw-csv data/e2e_test/apple_reviews_raw.csv \
  --raw-jsonl-fallback tests/fixtures/controlled_reviews.json \
  --clean-out data/e2e_test/apple_reviews_clean.csv \
  --summary-out data/e2e_test/cleaning_summary.csv

python -m appstore_pipeline.db.load_reviews \
  --raw-csv data/e2e_test/apple_reviews_raw.csv \
  --clean-csv data/e2e_test/apple_reviews_clean.csv \
  --cleaning-version controlled_clean_v1 \
  --config-path config/e2e_test.yaml \
  --target-reviews 50 \
  --per-app 20 \
  --max-pages 1 \
  --summary-out data/e2e_test/load_first.json
```

Run the loader command a second time against the same database. The expected
behavior is a new `ingestion_runs` row, zero new `raw_reviews`, zero new
`cleaned_reviews`, zero new `review_quality_flags`, and duplicate diagnostics in
`ingestion_errors`. The latest checked results are documented in
[../docs/database_integration_test_report.md](../docs/database_integration_test_report.md).

## Design Goal

The schema is designed to make the pipeline traceable and extensible. Each review can be linked back to the app, source, ingestion run, raw payload, cleaned version, and quality flags.
