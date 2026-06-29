# Apple App Store Reviews EDA

## 1. Objective

In this project, I built a collect -> clean -> analyze pipeline for Apple App Store reviews. The main goal was to check whether these reviews are good enough to use for later analysis, such as sentiment analysis, topic modeling, or finding common user complaints.

## 2. Data Collection Method

- I stored the app list in `config/apps.yaml`, including the app name, App Store ID, category, and country.
- The collection script looks up app metadata through Apple's public iTunes endpoints and then pulls recent customer review RSS pages.
- I kept a `collected_at` field in each row so future runs can check when the data was collected and avoid mixing old and new data too blindly.
- Raw CSV file: `data/raw/apple_reviews_raw.csv`.
- Cleaned CSV file: `data/processed/apple_reviews_clean.csv`.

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

Overall, the dataset covers several common app categories and has the main fields I need for this EDA: ratings, review text, dates, app names, and a few data-quality fields.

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
- Rating suitability: Yes. The dataset has a lot of both low-rating and high-rating reviews, which is useful because the later analysis will not only be looking at one type of user opinion.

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
- Since the public review feed is recent-first, this data is especially useful for tracking newer feedback over time.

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

- I think the dataset has the basic fields needed for sentiment analysis, topic analysis, freshness checks, and app/category comparisons.
- Very short reviews are probably not useful for topic modeling, so I would either filter them out or give them less weight.
- Some reviews are not in English, so I would need to either analyze them by language or filter to English before using an English-only model.
- Duplicate checks should still run every time new data is collected because repeated pulls from the public feed can overlap.

## 6. Risks / Limitations

- Apple's public endpoints are not controlled by this project, so they could change, throttle requests, or return fewer pages than expected.
- The review feed is recent-first, so this should not be treated as a full historical dataset.
- The apps I selected affect the category balance and rating mix, so the results may be biased toward those app types.
- User names should be treated carefully if this data is ever shared outside the local project.

## 7. Recommendation for Next Pipeline Stage

Is this dataset strong enough for the next stage? Yes. Based on this EDA, I think the dataset is strong enough to continue with the next version of the pipeline.

For the next step, I would keep the recurring collection process, add more apps or categories if needed, and then build sentiment analysis, topic modeling, and issue/request classification on top of the cleaned dataset.
