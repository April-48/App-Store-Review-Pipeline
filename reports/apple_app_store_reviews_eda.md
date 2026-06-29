# Apple App Store Reviews EDA

Generated at: 2026-06-29 18:36:27 UTC

## 1. Objective

Build a reproducible collect -> clean -> analyze pipeline to decide whether Apple App Store reviews are usable for downstream analysis.

## 2. Data Collection Method

- App seeds are stored in `config/apps.yaml` with app name, App Store ID, category, and country.
- The collector resolves app metadata through Apple's public iTunes endpoints and pulls recent customer review RSS pages.
- Each record includes `collected_at` so repeated runs can support incremental ingestion and freshness checks.
- Raw delivery CSV: `data/raw/apple_reviews_raw.csv`.
- Cleaned dataset: `data/processed/apple_reviews_clean.csv`.

## 3. Dataset Overview

- Total reviews: 10,000
- Number of apps: 20
- Number of categories: 11
- Date range: 2024-02-20T15:30:14+00:00 to 2026-06-28T13:18:16+00:00
- Average rating: 3.16
- Average review length: 34.5 words / 181.2 chars
- Duplicate content-key rate: 0.00%
- Mean missing rate for key fields: 0.00%

## 4. Exploratory Analysis

### A. Overall Dataset Summary

The dataset covers multiple consumer app categories and includes the core fields needed for rating, text, freshness, and data-quality analysis.

### B. Rating Distribution

| Value | Count |
|---|---:|
| 1 | 3622 |
| 2 | 675 |
| 3 | 671 |
| 4 | 581 |
| 5 | 4451 |

- Five-star reviews: 4,451 (44.51%).
- One- and two-star reviews: 4,297 (42.97%).
- Rating suitability: Yes. The dataset contains enough low-rating and high-rating reviews to support sentiment/topic analysis.

![Rating distribution](../outputs/charts/rating_distribution.png)

### C. Review Length

- Average word count: 34.5.
- Median word count: 20.0.
- Short reviews, <= 3 words: 1,281 (12.81%).
- Exact low-information phrases (`good`, `nice`, `love it`): 51 (0.51%).

![Review length distribution](../outputs/charts/review_length_distribution.png)

### D. Timestamp Distribution

- Oldest review date: 2024-02-20T15:30:14+00:00.
- Latest review date: 2026-06-28T13:18:16+00:00.
- The public review feed is recent-first, making it suitable for recurring ingestion and freshness monitoring.

![Reviews over time](../outputs/charts/reviews_over_time.png)

### E. App Coverage

| Value | Count |
|---|---:|
| ChatGPT | 500 |
| Facebook | 500 |
| WhatsApp Messenger | 500 |
| Walmart: Shopping & Savings | 500 |
| Snapchat | 500 |
| Spotify: Music and Podcasts | 500 |
| Netflix | 500 |
| YouTube | 500 |
| Amazon Shopping | 500 |
| Target: Shop. Style. Save. | 500 |
| PayPal - Pay, Send, Save | 500 |
| Chase Mobile®: Bank & Invest | 500 |
| MyFitnessPal: Calorie Counter | 500 |
| Calm | 500 |
| Uber - Request a ride | 500 |
| Airbnb | 500 |
| Coursera: Grow your career | 500 |
| DoorDash: Food, Grocery, More | 500 |
| Starbucks | 500 |
| Google Maps | 500 |

![App coverage](../outputs/charts/app_coverage.png)

### F. Category Coverage

| Value | Count |
|---|---:|
| Social | 1500 |
| Shopping | 1500 |
| Entertainment | 1000 |
| Finance | 1000 |
| Health | 1000 |
| Travel | 1000 |
| Food | 1000 |
| Productivity | 500 |
| Music | 500 |
| Education | 500 |
| Navigation | 500 |

![Category coverage](../outputs/charts/category_coverage.png)

### G. Missing Fields

| Field | Missing or Blank Count | Missing Rate |
|---|---:|---:|
| review_text | 0 | 0.00% |
| title | 2 | 0.02% |
| version | 0 | 0.00% |
| review_date | 0 | 0.00% |
| rating | 0 | 0.00% |

![Missing fields](../outputs/charts/missing_fields.png)

### H. Duplicate Review Detection

- Duplicate `review_id` rows flagged: 0 (0.00%).
- Duplicate `app_id + review_text + rating + review_date` rows flagged: 0 (0.00%).
- Duplicate text across all apps flagged: 406 (4.06%).

![Duplicate summary](../outputs/charts/duplicate_summary.png)

### I. Language and Formatting Issues

- Non-English sampled reviews: 1,276 (12.76% of sampled rows).
- Reviews with emoji or high-codepoint symbols: 522 (5.22%).
- Reviews with newline characters: 789 (7.89%).
- Reviews with HTML-like text: 0 (0.00%).
- Reviews with likely mojibake: 1 (0.01%).
- Reviews that are mostly all caps: 68 (0.68%).

| Value | Count |
|---|---:|
| en | 8594 |
| es | 355 |
| too_short | 84 |
| so | 80 |
| af | 73 |
| de | 59 |
| fr | 55 |
| ar | 48 |
| ro | 47 |
| ca | 47 |
| unknown | 46 |
| it | 44 |
| no | 44 |
| sl | 40 |
| da | 40 |
| nl | 38 |
| tl | 30 |
| id | 24 |
| ru | 24 |
| pt | 23 |

![Language distribution](../outputs/charts/language_distribution.png)

## 5. Data Quality Findings

- The dataset has the fields needed for basic sentiment, topic, freshness, and app/category coverage analysis.
- Short low-information reviews should be filtered or downweighted for topic modeling.
- Multilingual content should be routed through language-specific analysis or filtered for English-only models.
- Duplicate checks should run on every ingestion because repeated public-feed pulls can overlap.

## 6. Risks / Limitations

- Apple's public endpoints can change, throttle, or return fewer pages than requested.
- The review feed is recent-first and is not a complete historical archive.
- App seed selection can bias category coverage and rating mix.
- User names should be treated as potentially sensitive if data is shared outside this local project.

## 7. Recommendation for Next Pipeline Stage

Is this dataset strong enough for downstream use? Yes. Based on the EDA, this dataset is strong enough for the next MVP pipeline stage.

Recommended next stage: keep the recurring ingestion wrapper, expand app/category seeds as needed, then add sentiment analysis, topic modeling, and issue/request classification on top of the cleaned dataset.
