# Controlled End-to-End Database Integration Test

## Test Objective

This test verifies that the Apple App Store review pipeline can materialize a
fixed collected raw snapshot, clean it, load it into PostgreSQL, preserve raw
records separately from cleaned records, record quality issues, and avoid
duplicate review inserts when the exact same input is loaded a second time.

## Test Environment

- Database: PostgreSQL 16 via Docker Compose
- Test database: `appstore_reviews_e2e_codex`
- Source fixture: `tests/fixtures/controlled_reviews.json`
- Materialized raw CSV: `data/e2e_test/apple_reviews_raw.csv`
- Materialized clean CSV: `data/e2e_test/apple_reviews_clean.csv`
- Config: `config/e2e_test.yaml`
- Number of apps: 3
- Raw records in controlled snapshot: 50
- Test date: 2026-07-20
- Branch: `basic-database-integration`
- Base commit before this patch: `9880b87`

## Cleaning Results

- Raw records received: 50
- Cleaned records written: 44
- Duplicate rows removed by cleaning: 2
- Missing title rows: 3
- Missing version rows: 3
- Missing review text rows: 1
- Invalid rating rows: 1
- Invalid date rows: 1
- Invalid app ID rows: 1

## First Load Results

- Ingestion run ID: `8c83a2ce-e636-42a2-9050-a46bf184e0ec`
- Ingestion run status: `partial`
- Raw rows collected: 50
- Raw records inserted: 46
- Cleaned records inserted: 44
- Duplicate raw records skipped: 2
- Quality flags created: 11
- Excluded records: 4
- Failed records: 2
- Ingestion errors recorded: 6
- Source records after load: 1
- App records after load: 3

The run is `partial` by design because the controlled fixture includes invalid
rows. The invalid rows were recorded in `ingestion_errors` and did not crash or
roll back the batch.

## Repeated Load Results

- Ingestion run ID: `db21f2ef-8057-49ea-a8d7-8ea9bbbae305`
- Ingestion run status: `partial`
- Raw rows collected: 50
- Raw records inserted: 0
- Cleaned records inserted: 0
- Duplicate raw records skipped: 48
- Duplicate cleaned records skipped: 44
- Quality flags created: 0
- Failed records: 2
- Ingestion errors recorded during second run: 50

The second run used the exact same raw and clean CSV files. It created a new
`ingestion_runs` row, but did not increase `raw_reviews`, `cleaned_reviews`, or
`review_quality_flags`.

## Final Table Counts

| Table | Count |
| --- | ---: |
| `sources` | 1 |
| `app_categories` | 2 |
| `apps` | 3 |
| `ingestion_runs` | 2 |
| `raw_reviews` | 46 |
| `cleaned_reviews` | 44 |
| `review_quality_flags` | 11 |
| `ingestion_errors` | 56 |

## Quality Flags

| Flag type | Count |
| --- | ---: |
| `missing_review_date` | 1 |
| `missing_review_text` | 1 |
| `missing_title` | 3 |
| `missing_version` | 3 |
| `short_text` | 3 |

## Exclusions And Errors

| Pipeline stage | Error type | Count |
| --- | --- | ---: |
| `cleaning` | `excluded_from_clean_output` | 2 |
| `deduplication` | `duplicate_content` | 3 |
| `deduplication` | `duplicate_review_id` | 47 |
| `validation` | `invalid_rating` | 2 |
| `validation` | `missing_app_id` | 2 |

The second run adds expected duplicate diagnostics to `ingestion_errors`. That
table is run-level metadata, so it grows while review tables remain unchanged.

## Relationship Checks

| Check | Result |
| --- | ---: |
| Apps without valid sources | 0 |
| Raw reviews without valid apps | 0 |
| Cleaned reviews without raw records | 0 |
| Quality flags without valid raw or cleaned records | 0 |
| Reviews without valid ingestion runs | 0 |

## Conclusion

The controlled batch completed the collection-fixture, cleaning, and PostgreSQL
loading path successfully. The first run inserted the expected source, app, raw
review, cleaned review, quality flag, and diagnostic records. The second run
used the same database and the exact same input files; existing reviews were
identified as duplicates and were not inserted again. All checked foreign-key
relationships remained valid after both runs.
