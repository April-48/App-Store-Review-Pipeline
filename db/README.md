# Database Setup

This folder contains the initial SQL schema design for the Apple App Store review pipeline.

## Local Setup

Start PostgreSQL:

```bash
docker compose up -d
```

Apply the schema:

```bash
psql postgresql://appstore_user:appstore_password@localhost:5432/appstore_reviews -f db/schema.sql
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

## Loading Existing CSV Outputs

After applying the schema, load the current pipeline outputs into PostgreSQL:

```bash
python -m appstore_pipeline.db.load_reviews \
  --raw-csv data/raw/apple_reviews_raw.csv \
  --clean-csv data/processed/apple_reviews_clean.csv
```

The loader reads `DATABASE_URL` from the environment. Copy `.env.example` to `.env` for local development.

## Design Goal

The schema is designed to make the pipeline traceable and extensible. Each review can be linked back to the app, source, ingestion run, raw payload, cleaned version, and quality flags.
