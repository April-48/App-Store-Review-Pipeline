# Apple App Store Review Pipeline

This repo is a reproducible data collection, cleaning, database loading, and EDA project for validating Apple App Store reviews as a downstream data source.

It is intentionally not a user-facing app. The MVP flow is:

```text
collect -> clean -> analyze -> document -> decide whether the source is usable
```

The database-backed flow is:

```text
Apple App Store -> raw snapshot -> cleaning -> PostgreSQL -> validation summary -> EDA/report
```

## Project Structure

```text
.
├── README.md
├── requirements.txt
├── docker-compose.yml
├── config/
│   ├── apps.yaml
│   ├── live_e2e_test.yaml
│   └── app_queries.csv
├── db/
│   ├── schema.sql
│   └── README.md
├── docs/
│   ├── database_schema.md
│   ├── database_integration_test_report.md
│   └── live_database_integration_test_report.md
├── appstore_pipeline/
│   ├── apple_api.py
│   ├── collector.py
│   ├── cleaning.py
│   ├── analysis.py
│   ├── db/
│   │   └── load_reviews.py
│   └── *_cli.py
├── data/
│   ├── raw/
│   └── processed/
├── scripts/
│   ├── collect_reviews.py
│   ├── clean_reviews.py
│   ├── analyze_reviews.py
│   └── pull_incremental.sh
├── notebooks/
│   └── eda_app_store_reviews.ipynb
├── outputs/
│   ├── charts/
│   ├── cleaning_summary.csv
│   └── summary_stats.csv
├── reports/
│   ├── apple_app_store_reviews_eda.md
│   └── appstore_eda_findings.md
└── tests/
    ├── test_schema.py
    └── test_db_loader.py
```

The thin scripts in `scripts/` call reusable modules in `appstore_pipeline/`, so collection, cleaning, and analysis logic can be tested or extended independently.

## Reports

- [Main EDA report](reports/apple_app_store_reviews_eda.md)
- [EDA findings summary](reports/appstore_eda_findings.md)
- [Controlled PostgreSQL integration test](docs/database_integration_test_report.md)
- [Small live PostgreSQL integration test](docs/live_database_integration_test_report.md)

## Database Schema Design

The pipeline now includes a SQL-based database schema and a working PostgreSQL loader under `db/schema.sql`, `docs/database_schema.md`, and `appstore_pipeline/db/load_reviews.py`.

The schema separates source metadata, app metadata, ingestion runs, raw review records, cleaned review records, data quality flags, and ingestion errors. This makes the storage layer traceable, idempotent, and extensible for future analysis and modeling.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If you do not activate the virtual environment, call `.venv/bin/python` explicitly in the commands below.

## 1. Configure Apps

Edit `config/apps.yaml` to change the app list. Each app supports:

```yaml
apps:
  - app_name: ChatGPT
    app_id: 6448311069
    category: Productivity
    country: us
```

The default config includes 20 apps across multiple categories. CSV seeds are still supported through `--apps config/app_queries.csv`.

## 2. Collect Reviews

Small smoke test:

```bash
.venv/bin/python scripts/collect_reviews.py --target-reviews 500 --per-app 50 --max-pages 2
```

Larger MVP pull:

```bash
.venv/bin/python scripts/collect_reviews.py --target-reviews 10000 --per-app 500 --max-pages 10 --sleep 0.35
```

Outputs:

```text
data/raw/appstore_reviews_raw.jsonl
data/raw/apple_reviews_raw.csv
data/raw/app_metadata.jsonl
data/raw/collection_state.json
```

`apple_reviews_raw.csv` uses the delivery fields:

```text
app_name, app_id, category, country, review_id, rating, title,
review_text, review_date, version, user_name, source, collected_at
```

## 3. Clean Reviews

```bash
.venv/bin/python scripts/clean_reviews.py
```

The cleaner:

- removes exact duplicate rows
- deduplicates by `review_id`
- checks duplicate `app_id + review_text + rating + review_date`
- normalizes dates
- removes invalid ratings, missing app IDs, invalid dates, and empty review text
- writes missing and duplicate counts

Outputs:

```text
data/processed/apple_reviews_clean.csv
outputs/cleaning_summary.csv
```

## 4. Analyze Reviews

```bash
.venv/bin/python scripts/analyze_reviews.py
```

Outputs:

```text
data/processed/apple_reviews_analyzed.csv
data/processed/apple_reviews_analyzed.parquet
outputs/summary_stats.csv
outputs/charts/rating_distribution.png
outputs/charts/review_length_distribution.png
outputs/charts/reviews_over_time.png
outputs/charts/app_coverage.png
outputs/charts/category_coverage.png
outputs/charts/missing_fields.png
outputs/charts/duplicate_summary.png
outputs/charts/language_distribution.png
reports/apple_app_store_reviews_eda.md
```

The report covers:

- overall dataset summary
- rating distribution and rating imbalance
- review length and short low-information comments
- timestamp coverage
- app coverage
- category coverage
- missing fields
- duplicate detection
- language and formatting issues
- final recommendation for downstream use

## 5. Load Reviews into PostgreSQL

Start PostgreSQL:

```bash
docker compose up -d

psql \
  postgresql://appstore_user:appstore_password@localhost:5432/appstore_reviews \
  -f db/schema.sql
```

Run a controlled batch first:

```bash
.venv/bin/python -m appstore_pipeline.db.load_reviews \
  --raw-csv data/raw/apple_reviews_raw.csv \
  --clean-csv data/processed/apple_reviews_clean.csv \
  --batch-size 100 \
  --summary-out outputs/db_load_summary.json
```

Then repeat the complete live workflow—collect into a second snapshot, clean
that snapshot, and load it into the same database—to verify idempotency. The
second load should create a new ingestion run, count duplicate review IDs or
repeated content, avoid duplicate raw review inserts, and keep
`raw_reviews -> cleaned_reviews -> review_quality_flags` relationships intact.

The loader records:

- source, app, and category metadata
- ingestion run status and row counters
- immutable raw review records
- newly inserted cleaned review records linked to raw reviews
- quality flags for missing or low-quality fields
- duplicate, missing, excluded, and failed rows in `ingestion_errors`
- JSON load summary in `outputs/db_load_summary.json`

Helpful validation queries are documented in [db/README.md](db/README.md).

## Controlled PostgreSQL E2E Test

Use the fixed controlled fixture when you need to prove the database path without
depending on live Apple API results:

```bash
.venv/bin/python scripts/clean_reviews.py \
  --raw-csv data/e2e_test/apple_reviews_raw.csv \
  --raw-jsonl-fallback tests/fixtures/controlled_reviews.json \
  --clean-out data/e2e_test/apple_reviews_clean.csv \
  --summary-out data/e2e_test/cleaning_summary.csv
```

Initialize a clean test database, then run the loader:

```bash
.venv/bin/python -m appstore_pipeline.db.load_reviews \
  --raw-csv data/e2e_test/apple_reviews_raw.csv \
  --clean-csv data/e2e_test/apple_reviews_clean.csv \
  --cleaning-version controlled_clean_v1 \
  --config-path config/e2e_test.yaml \
  --target-reviews 50 \
  --per-app 20 \
  --max-pages 1 \
  --summary-out data/e2e_test/load_first.json
```

Run the exact same loader command again against the same database. The repeated
run should create one more `ingestion_runs` row while leaving `raw_reviews`,
`cleaned_reviews`, and `review_quality_flags` unchanged. The recorded result is
in [docs/database_integration_test_report.md](docs/database_integration_test_report.md).

## Incremental Ingestion

Append mode keeps existing raw output and adds only unseen reviews:

```bash
.venv/bin/python scripts/collect_reviews.py \
  --append \
  --per-app 50 \
  --max-pages 2 \
  --max-new-reviews 1000

.venv/bin/python scripts/clean_reviews.py
.venv/bin/python -m appstore_pipeline.db.load_reviews \
  --raw-csv data/raw/apple_reviews_raw.csv \
  --clean-csv data/processed/apple_reviews_clean.csv
.venv/bin/python scripts/analyze_reviews.py
```

The `collected_at` column is preserved for recurring ingestion and freshness checks. PostgreSQL loading is idempotent, so repeated incremental runs create a new `ingestion_runs` record without duplicating existing `raw_reviews`.

## Scheduler Wrapper

`scripts/pull_incremental.sh` runs append collection, cleaning, PostgreSQL loading, and analysis. It is suitable for cron or launchd once the virtual environment exists and PostgreSQL is reachable.

Useful scheduler environment variables:

- `DB_LOAD_ENABLED=0` skips PostgreSQL loading for file-only runs.
- `DB_BATCH_SIZE=100` limits the database load for a controlled scheduled test.
- `DB_LOAD_SUMMARY=outputs/db_load_summary.json` changes the loader summary path.

## Notes

The collector uses Apple's public iTunes Search/Lookup endpoints and App Store customer review RSS JSON feeds. These public endpoints can change or throttle access, so raw snapshots, logging, retry behavior, and data quality checks are part of the MVP design.
