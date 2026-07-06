# Apple App Store Review Pipeline

This repo is a reproducible data collection, cleaning, and EDA project for validating Apple App Store reviews as a downstream data source.

It is intentionally not a user-facing app. The MVP flow is:

```text
collect -> clean -> analyze -> document -> decide whether the source is usable
```

## Project Structure

```text
.
├── README.md
├── requirements.txt
├── docker-compose.yml
├── config/
│   ├── apps.yaml
│   └── app_queries.csv
├── db/
│   ├── schema.sql
│   └── README.md
├── docs/
│   └── database_schema.md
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
    └── test_schema.py
```

The thin scripts in `scripts/` call reusable modules in `appstore_pipeline/`, so collection, cleaning, and analysis logic can be tested or extended independently.

## Reports

- [Main EDA report](reports/apple_app_store_reviews_eda.md)
- [EDA findings summary](reports/appstore_eda_findings.md)

## Database Schema Design

The pipeline now includes an initial SQL-based database schema design under `db/schema.sql` and `docs/database_schema.md`.

The schema separates source metadata, app metadata, ingestion runs, raw review records, cleaned review records, and data quality flags. This makes the storage layer more traceable and extensible for future analysis and modeling.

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

## Incremental Ingestion

Append mode keeps existing raw output and adds only unseen reviews:

```bash
.venv/bin/python scripts/collect_reviews.py \
  --append \
  --per-app 50 \
  --max-pages 2 \
  --max-new-reviews 1000

.venv/bin/python scripts/clean_reviews.py
.venv/bin/python scripts/analyze_reviews.py
```

The `collected_at` column is preserved for recurring ingestion and freshness checks.

## Scheduler Wrapper

`scripts/pull_incremental.sh` runs append collection followed by cleaning and analysis. It is suitable for cron or launchd once the virtual environment exists.

## Notes

The collector uses Apple's public iTunes Search/Lookup endpoints and App Store customer review RSS JSON feeds. These public endpoints can change or throttle access, so raw snapshots, logging, retry behavior, and data quality checks are part of the MVP design.
