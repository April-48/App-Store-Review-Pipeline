# Apple App Store Reviews EDA Findings

## Objective

For this EDA, I wanted to see whether Apple App Store reviews are a strong enough data source for the next part of the data pipeline project.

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

The collector uses Apple's most recent review feed, so I expected the dataset to lean more toward recent reviews, especially for apps with a lot of review activity.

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

For language detection, the configured sample did not produce detailed language labels in this run. Because of that, the language result is something I would want to improve before doing language-specific analysis.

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

- Apple's public review feed can change or throttle access, so I would keep retries, logging, and raw data snapshots in the collection step.
- Since the feed is sorted by most recent reviews, this version of the dataset is better for current customer feedback than for long-term historical analysis.
- The apps I choose affect the category balance. If the later model needs wider coverage, I should keep expanding the app seed list.
- User names and user profile URIs should be treated as sensitive and removed or hashed before sharing the data more broadly.
- Short reviews may not help much with topic modeling or bug extraction, but they can still be useful for ratings and overall satisfaction.

## Suitability Assessment

My main standard for this dataset is whether it has enough rows, enough app/category variety, very little missing review text, and a low duplicate rate. If it meets those conditions, I would consider it suitable for the next pipeline stage. If not, the next step would be to add more apps, collect more countries, or reduce how much the dataset depends on only a few apps.

## Next Steps

- Expand the app seed list by category and country.
- Add incremental collection so future runs only append new reviews.
- Add topic modeling, sentiment analysis, bug/feature-request classification, and language-specific filtering.
