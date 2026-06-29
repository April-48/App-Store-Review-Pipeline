# Apple App Store Reviews EDA Findings

Generated at: 2026-06-26 00:30:35 UTC

## Objective

Evaluate whether Apple App Store reviews are a strong enough source for the next data pipeline phase.

## Dataset Snapshot

- Total reviews: 1,091
- Unique apps: 22
- Unique categories: 8
- Review date range: 2026-04-07 07:18:19+00:00 to 2026-06-24 20:31:29+00:00
- Median review length: 23.0 words
- Mean review length: 34.7 words

## Rating Distribution

| Value | Count |
|---|---:|
| 1 | 449 |
| 2 | 102 |
| 3 | 78 |
| 4 | 87 |
| 5 | 375 |

![Rating distribution](figures/rating_distribution.png)

## Review Length

- Short reviews, <= 3 words: 119 (10.91%)
- Very long reviews, >= p99: 12 (1.10%)

![Review length distribution](figures/review_length_distribution.png)

## Timestamp Coverage

The collector uses Apple's most recent review feed, so the dataset is expected to lean toward recent reviews for high-volume apps.

![Monthly review volume](figures/monthly_reviews.png)

## App and Category Coverage

Top categories:

| Value | Count |
|---|---:|
| Productivity | 225 |
| Entertainment | 211 |
| Photo & Video | 155 |
| Social Networking | 150 |
| Music | 150 |
| Business | 100 |
| News | 50 |
| Lifestyle | 50 |

![Category coverage](figures/category_coverage.png)

Top apps:

| Value | Count |
|---|---:|
| TikTok - Videos, Shop & LIVE | 61 |
| Instagram | 55 |
| Todoist: To Do List & Calendar | 50 |
| Notion: Notes, Tasks, AI | 50 |
| Microsoft Outlook | 50 |
| Gmail - Email by Google | 50 |
| Amazon Music: Songs & Podcasts | 50 |
| Pandora: Music & Podcasts | 50 |
| Spotify: Music and Podcasts | 50 |
| Hulu: Stream TV shows & movies | 50 |
| Disney+ | 50 |
| Netflix | 50 |
| YouTube | 50 |
| Indeed Job Search | 50 |
| LinkedIn: Community & Network | 50 |
| Pinterest | 50 |
| Reddit | 50 |
| Snapchat | 50 |
| Messenger | 50 |
| WhatsApp Messenger | 50 |
| Facebook | 50 |
| Microsoft Word | 25 |

![App coverage](figures/app_coverage_top25.png)

## Missing Fields

| Field | Missing Rate |
|---|---:|
| review_id | 0.00% |
| app_id | 0.00% |
| review_length_chars | 0.00% |
| language_detected | 0.00% |
| collected_at | 0.00% |
| content_type | 0.00% |
| vote_count | 0.00% |
| vote_sum | 0.00% |
| app_version | 0.00% |
| user_uri | 0.00% |
| user_name | 0.00% |
| review_date | 0.00% |
| review | 0.00% |
| title | 0.00% |
| rating | 0.00% |
| bundle_id | 0.00% |
| seller_name | 0.00% |
| primary_genre | 0.00% |
| target_category | 0.00% |
| country | 0.00% |
| app_name | 0.00% |
| review_length_words | 0.00% |

## Duplicate Checks

- Duplicate review IDs within app: 0 (0.00%)
- Duplicate text within same app: 4 (0.37%)
- Duplicate text across all apps: 14 (1.28%)

## Language and Formatting

Detected language counts. Rows beyond the configured language sample size are marked as not_sampled.

| Value | Count |
|---|---:|
| langdetect_missing | 1091 |

| Formatting Signal | Count | Rate |
|---|---:|---:|
| contains_url | 0 | 0.00% |
| contains_html | 0 | 0.00% |
| contains_newline | 73 | 6.69% |
| contains_emoji_or_symbol | 55 | 5.04% |
| missing_or_empty_review | 0 | 0.00% |

## Data Quality Concerns

- Apple's public review feed can change or throttle access, so the collection layer should keep retries, logging, and raw data snapshots.
- The feed is sorted by most recent reviews, so this MVP is better for current customer feedback than for long-term historical analysis.
- App selection affects category balance. If downstream modeling needs broad coverage, keep expanding the app seed list.
- User names and user profile URIs should be treated as potentially sensitive and removed or hashed before broader sharing.
- Short reviews may add little semantic value for topic modeling or bug extraction, but they are still useful for rating and satisfaction analysis.

## Suitability Assessment

If the dataset has 10k+ rows, broad app/category coverage, low missing review text, and acceptable duplicate rates, it is suitable for the next MVP pipeline stage. If it falls short, the next step is to add more apps, collect additional countries, or lower per-app concentration.

## Next Steps

- Expand app seeds by category and country.
- Add incremental collection so future runs append only new reviews.
- Add topic modeling, sentiment analysis, bug/feature-request classification, and language-specific filtering.
