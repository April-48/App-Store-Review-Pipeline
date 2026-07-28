# Small Live PostgreSQL Test

## Why I Did This Test

I had already tested the database with a fixed test file. This time, I wanted
to test it with fresh reviews from the Apple App Store.

The test followed these steps:

```text
collect reviews
clean the data
load the data into PostgreSQL
repeat the same process
check the database
```

The main question was simple: if I run the process again, will the database
save the same reviews twice?

## Test Setup

- Test date: July 27, 2026
- Branch: `live-database-integration-test`
- Database: `appstore_reviews`
- Storefront: United States (`us`)
- Config file: `config/live_e2e_test.yaml`
- Apps: ChatGPT and Spotify
- Reviews wanted: 51 reviews from each app
- Page limit: 2 pages for each app
- Total reviews wanted: 102
- Cleaning version: `live_clean_v1`

I used the same database for both runs. I did not delete or rebuild it.

I also collected the reviews from Apple again for Run 2. I did not simply load
the CSV from Run 1 a second time.

## Database Before the Test

The database already had some data before this test.

| Table | Starting Count |
| --- | ---: |
| `sources` | 1 |
| `apps` | 1 |
| `ingestion_runs` | 2 |
| `raw_reviews` | 100 |
| `cleaned_reviews` | 100 |
| `review_quality_flags` | 10 |
| `ingestion_errors` | 100 |

These numbers gave me a starting point. I used them to check what changed after
the two new runs.

## Run 1: Collecting Reviews

The first collection worked as expected.

| Item | Result |
| --- | ---: |
| Apps requested | 2 |
| Apps found | 2 |
| App information requests | 2 |
| Review page requests | 4 |
| Total Apple requests | 6 |
| Successful requests | 6 |
| Failed requests | 0 |
| Empty review pages | 0 |
| Reviews collected | 102 |

The file had 51 ChatGPT reviews and 51 Spotify reviews.

I checked the raw data before cleaning it:

| Raw Data Check | Result |
| --- | ---: |
| Total rows | 102 |
| Unique review IDs | 102 |
| Repeated review IDs | 0 |
| Missing review text | 0 |
| Ratings outside 1–5 | 0 |
| Missing review dates | 0 |

I did not find any failed, empty, or unusual Apple responses.

## Run 1: Cleaning the Data

All 102 reviews passed the cleaning step.

| Item | Result |
| --- | ---: |
| Raw rows received | 102 |
| Clean rows created | 102 |
| Repeated rows removed | 0 |
| Invalid rows removed | 0 |
| Missing titles | 0 |
| Missing app versions | 0 |

No reviews were removed during cleaning.

The database later added 14 `short_text` flags. This means that 14 reviews had
very short text. These reviews were still saved in the clean table. A quality
flag is only a note about the data. It does not mean that the review failed.

## Run 1: Loading the Database

The first load added all 102 reviews.

| Item | Result |
| --- | ---: |
| New raw reviews | 102 |
| New clean reviews | 102 |
| Repeated raw reviews skipped | 0 |
| Repeated clean reviews skipped | 0 |
| Quality flags added | 14 |
| Reviews removed by cleaning | 0 |
| Real load errors | 0 |
| Run status | `success` |

Run 1 ID:

```text
2b0b385c-7179-4026-a7f4-28d5ef2acf3d
```

## Run 2: Repeating the Full Process

For Run 2, I used the same apps, country, page limit, and database. I made a new
set of requests to Apple.

| Item | Result |
| --- | ---: |
| Apps requested | 2 |
| Apps found | 2 |
| App information requests | 2 |
| Review page requests | 4 |
| Total Apple requests | 6 |
| Successful requests | 6 |
| Failed requests | 0 |
| Empty review pages | 0 |
| Reviews collected | 102 |
| Clean reviews created | 102 |

The second collection returned the same 102 review IDs as Run 1. This was useful
because it tested how the database handles repeated data.

## Run 2: Loading the Database

The second load created a new run record. However, it did not save the same
reviews again.

| Item | Result |
| --- | ---: |
| New raw reviews | 0 |
| Repeated raw reviews skipped | 102 |
| New clean reviews | 0 |
| Repeated clean reviews skipped | 102 |
| New quality flags | 0 |
| Real load errors | 0 |
| Run status | `success` |

Run 2 ID:

```text
04fbb13b-3792-4b64-a346-377efd3db811
```

The database saved 102 notes about the skipped reviews. Each note used:

```text
stage: deduplication
type: duplicate_review_id
level: info
```

These notes are not real errors. They only show that the review was already in
the database. Because there were no real failures, Run 2 still had a `success`
status.

## Database Checks

After both runs, I checked the links between the database tables.

| Check | Problems Found |
| --- | ---: |
| Apps without a source | 0 |
| Raw reviews without an app | 0 |
| Raw reviews without a run | 0 |
| Clean reviews without a raw review | 0 |
| Quality flags without a review | 0 |
| Repeated raw review keys | 0 |
| Repeated clean review and cleaning-version pairs | 0 |
| More clean reviews than raw reviews | 0 |

All checks returned zero problems.

## Database After the Test

| Table | Before | After | Change |
| --- | ---: | ---: | ---: |
| `sources` | 1 | 1 | 0 |
| `apps` | 1 | 2 | +1 |
| `ingestion_runs` | 2 | 4 | +2 |
| `raw_reviews` | 100 | 202 | +102 |
| `cleaned_reviews` | 100 | 202 | +102 |
| `review_quality_flags` | 10 | 24 | +14 |
| `ingestion_errors` | 100 | 202 | +102 |

The number of run records increased by two. This is correct because I completed
two runs.

The raw and clean review counts only increased after Run 1. They did not
increase after Run 2. This shows that the same reviews were not saved twice.

The 102 new rows in `ingestion_errors` are the notes about skipped reviews from
Run 2. They are not failed reviews.

## Conclusion

The live test passed.

I collected fresh reviews from Apple two times. Both collections worked without
failed or empty responses. The cleaning step kept all 102 reviews in each run.

The first database load added 102 new reviews. The second load found the same
reviews and skipped them. It still created a new run record, and its status was
`success`.

The final database checks found no broken links and no repeated review records.
This test shows that the pipeline works with live Apple data and can safely run
again without saving the same reviews twice.
