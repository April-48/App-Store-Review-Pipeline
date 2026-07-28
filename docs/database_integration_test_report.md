# Controlled End-to-End Database Integration Test

## Goal

The goal of this test was to make sure the review pipeline works from start to
finish with a small, controlled dataset. I did not use the full review dataset
for this check because a smaller batch makes it easier to see exactly what was
inserted, skipped, flagged, or rejected.

The main question was:

Can the pipeline take a fixed batch of App Store review data, clean it, load it
into PostgreSQL, and then safely run again without creating duplicate review
records?

## Test Setup

I used a fixed test file instead of collecting fresh live data twice. This was
important because live App Store data can change between runs, which would make
the duplicate test harder to trust.

- Test database: `appstore_reviews_e2e_codex`
- Database system: PostgreSQL 16 with Docker Compose
- Test config: `config/e2e_test.yaml`
- Input fixture: `tests/fixtures/controlled_reviews.json`
- Raw CSV created for the test: `data/e2e_test/apple_reviews_raw.csv`
- Clean CSV created for the test: `data/e2e_test/apple_reviews_clean.csv`
- Number of apps in the batch: 3
- Number of raw review records: 50
- Test date: 2026-07-20
- Branch: `controlled-postgres-e2e`
- Base commit before this patch: `9880b87`

The fixture includes normal rows and a few intentionally messy rows. I included
these so the test would check more than just the happy path:

- normal reviews
- reviews with missing titles
- very short reviews
- reviews with missing versions
- duplicate reviews
- one row with an invalid rating
- one row with a missing app ID
- one row with empty review text
- one row with an invalid date

## What I Ran

First, I created the raw and cleaned CSV files from the controlled fixture:

```bash
.venv/bin/python scripts/clean_reviews.py \
  --raw-csv data/e2e_test/apple_reviews_raw.csv \
  --raw-jsonl-fallback tests/fixtures/controlled_reviews.json \
  --clean-out data/e2e_test/apple_reviews_clean.csv \
  --summary-out data/e2e_test/cleaning_summary.csv
```

Then I loaded the cleaned batch into PostgreSQL:

```bash
.venv/bin/python -m appstore_pipeline.db.load_reviews \
  --database-url postgresql+psycopg://appstore_user:appstore_password@localhost:5432/appstore_reviews_e2e_codex \
  --raw-csv data/e2e_test/apple_reviews_raw.csv \
  --clean-csv data/e2e_test/apple_reviews_clean.csv \
  --cleaning-version controlled_clean_v1 \
  --config-path config/e2e_test.yaml \
  --target-reviews 50 \
  --per-app 20 \
  --max-pages 1 \
  --summary-out data/e2e_test/load_first.json
```

After that, I ran the same load command again against the same database and the
same input files. This second run is the important repeat-run check.

## Cleaning Step

The controlled fixture started with 50 raw review records. After cleaning, 44
records were written to the clean CSV.

| Item | Count |
| --- | ---: |
| Raw records received | 50 |
| Cleaned records written | 44 |
| Duplicate rows removed | 2 |
| Missing title rows | 3 |
| Missing version rows | 3 |
| Missing review text rows | 1 |
| Invalid rating rows | 1 |
| Invalid date rows | 1 |
| Invalid app ID rows | 1 |

This means the cleaning step kept the usable records and removed rows that should
not become cleaned review records. The raw rows are still useful for auditing,
so the database load keeps valid raw rows even when they do not appear in the
cleaned output.

## First Database Load

The first database load inserted the source, app metadata, raw reviews, cleaned
reviews, and quality flags.

| Item | Count |
| --- | ---: |
| Raw rows collected | 50 |
| Raw records inserted | 46 |
| Cleaned records inserted | 44 |
| Duplicate raw records skipped | 2 |
| Quality flags created | 11 |
| Excluded records | 4 |
| Failed records | 2 |
| Error or exclusion records saved | 6 |
| Source records after load | 1 |
| App records after load | 3 |

The first ingestion run ID was:

```text
8c83a2ce-e636-42a2-9050-a46bf184e0ec
```

The status was `partial`. That is expected for this test because the fixture
intentionally includes invalid rows. The important part is that the bad rows did
not crash the whole load. They were recorded with reasons, and the valid rows
were still saved.

## Second Database Load

For the second load, I used the same database and the exact same raw and clean
CSV files.

| Item | Count |
| --- | ---: |
| Raw rows collected | 50 |
| Raw records inserted | 0 |
| Cleaned records inserted | 0 |
| Duplicate raw records skipped | 48 |
| Duplicate cleaned records skipped | 44 |
| Quality flags created | 0 |
| Failed records | 2 |
| Error or duplicate records saved in this run | 50 |

The second ingestion run ID was:

```text
db21f2ef-8057-49ea-a8d7-8ea9bbbae305
```

This is the main result of the test. The pipeline created a new ingestion run,
so the repeated run was recorded. At the same time, it did not insert the same
raw reviews again and did not insert the same cleaned reviews again.

## Final Database Counts

After both loads finished, the table counts were:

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

These numbers show the repeated run clearly:

- `ingestion_runs` increased from 1 to 2
- `raw_reviews` stayed at 46
- `cleaned_reviews` stayed at 44
- `review_quality_flags` stayed at 11

So the database recorded the second run, but it did not duplicate the review
data.

## Quality Flags

The quality flags were created for rows that had missing or low-quality fields.

| Flag type | Count |
| --- | ---: |
| `missing_review_date` | 1 |
| `missing_review_text` | 1 |
| `missing_title` | 3 |
| `missing_version` | 3 |
| `short_text` | 3 |

The second load did not create new copies of these flags, which is the expected
behavior.

## Errors, Exclusions, And Duplicate-Skip Records

The pipeline also saved records for rows that were invalid, excluded, or already
loaded. In this section, duplicate rows from a repeated load should be read as
expected skip records, not as true pipeline failures.

| Stage | Reason | Count |
| --- | --- | ---: |
| `cleaning` | `excluded_from_clean_output` | 2 |
| `deduplication` | `duplicate_content` | 3 |
| `deduplication` | `duplicate_review_id` | 47 |
| `validation` | `invalid_rating` | 2 |
| `validation` | `missing_app_id` | 2 |

The duplicate counts are higher after the second run because repeated rows are
recorded as skipped duplicates. This is useful because it shows what happened in
the second run instead of silently doing nothing. The true invalid input cases in
this controlled fixture were the invalid rating and missing app ID rows.

## Relationship Checks

I also checked that the rows still connect to each other correctly after both
loads.

| Check | Result |
| --- | ---: |
| Apps without a valid source | 0 |
| Raw reviews without a valid app | 0 |
| Cleaned reviews without a raw review | 0 |
| Quality flags without a valid review | 0 |
| Reviews without a valid ingestion run | 0 |

All relationship checks returned `0`, so there were no orphan records found.

## Extra Test Cases

After the main controlled load test, I also ran a few extra checks to make sure
the loader handles common follow-up cases.

### Full Test Suite

I ran the full pytest suite:

```bash
.venv/bin/python -m pytest
```

Result:

```text
14 passed
```

### Raw-Only Load

I added a test for loading raw records without a clean CSV. This matters because
sometimes the pipeline may save raw data first and clean it later.

The expected behavior is:

- raw records are saved
- no cleaned records are created
- the raw rows are not incorrectly marked as cleaning exclusions
- no cleaning error records are created just because the clean file is missing

The test passed with:

| Item | Count |
| --- | ---: |
| Raw records inserted | 2 |
| Cleaned records inserted | 0 |
| Cleaning exclusions | 0 |
| Error records | 0 |

### New Cleaning Version

I also added a test for running the same raw reviews with a new cleaning version.
This checks that the database can keep more than one cleaned version of the same
raw review when the cleaning logic changes later.

The expected behavior is:

- the raw reviews are not inserted again
- the second cleaning version can create new cleaned records
- both cleaning versions stay linked to the same raw reviews

The test passed with:

| Item | Count |
| --- | ---: |
| Raw records after both loads | 2 |
| Cleaned records after both loads | 4 |
| Cleaning versions saved | 2 |

## Conclusion

The controlled test passed. The first run loaded the controlled batch into
PostgreSQL and saved the expected source, app, raw review, cleaned review,
quality flag, and error records.

The second run used the same input files and the same database. It created a new
ingestion run, but it did not create duplicate raw reviews, duplicate cleaned
reviews, or duplicate quality flags.

This shows that the database integration works as a repeatable pipeline, not
just as a one-time load.
