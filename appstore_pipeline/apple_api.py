"""Client for Apple's public app metadata and review feed endpoints."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

import requests

from appstore_pipeline.models import AppSeed


SEARCH_URL = "https://itunes.apple.com/search"
LOOKUP_URL = "https://itunes.apple.com/lookup"
REVIEWS_URL = (
    "https://itunes.apple.com/{country}/rss/customerreviews/"
    "page={page}/id={app_id}/sortby=mostrecent/json"
)


class AppleAppStoreClient:
    """Small wrapper around the public Apple endpoints used by this MVP."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 20.0,
        sleep_seconds: float = 0.35,
        retries: int = 3,
        session: requests.Session | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.sleep_seconds = sleep_seconds
        self.retries = retries
        self.session = session or requests.Session()
        self.metrics = {
            "source_requests": 0,
            "source_request_attempts": 0,
            "source_request_successes": 0,
            "source_request_failures": 0,
            "source_not_found_responses": 0,
            "app_lookup_requests": 0,
            "review_page_requests": 0,
            "review_pages_with_reviews": 0,
            "review_pages_empty": 0,
        }
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 AppleWebKit/537.36 AppStoreReviewsEDA/1.0"
            )
        }

    def resolve_app(self, seed: AppSeed, country: str) -> dict[str, Any] | None:
        self.metrics["app_lookup_requests"] += 1
        if seed.app_id:
            data = self._request_json(
                LOOKUP_URL,
                params={"id": seed.app_id, "country": country},
            )
        else:
            data = self._request_json(
                SEARCH_URL,
                params={
                    "term": seed.term,
                    "country": country,
                    "media": "software",
                    "entity": "software",
                    "limit": 5,
                },
            )

        if not data or not data.get("results"):
            logging.warning("No app found for term=%r app_id=%r", seed.term, seed.app_id)
            return None

        result = data["results"][0]
        return {
            "seed_term": seed.term,
            "target_category": seed.target_category,
            "country": country,
            "app_id": str(result.get("trackId", seed.app_id)),
            "app_name": result.get("trackName") or seed.term,
            "seller_name": result.get("sellerName"),
            "bundle_id": result.get("bundleId"),
            "primary_genre": result.get("primaryGenreName"),
            "genres": result.get("genres", []),
            "average_user_rating": result.get("averageUserRating"),
            "user_rating_count": result.get("userRatingCount"),
            "version": result.get("version"),
            "release_date": result.get("releaseDate"),
            "current_version_release_date": result.get("currentVersionReleaseDate"),
            "track_view_url": result.get("trackViewUrl"),
        }

    def fetch_reviews_for_app(
        self,
        *,
        app: dict[str, Any],
        country: str,
        per_app: int,
        max_pages: int,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        seen: set[str] = set()

        for page in range(1, max_pages + 1):
            url = REVIEWS_URL.format(
                country=country.lower(),
                page=page,
                app_id=app["app_id"],
            )
            self.metrics["review_page_requests"] += 1
            data = self._request_json(url)
            entries = nested_get(data or {}, ["feed", "entry"], [])
            if isinstance(entries, dict):
                entries = [entries]
            if not entries:
                self.metrics["review_pages_empty"] += 1
                break
            self.metrics["review_pages_with_reviews"] += 1

            page_reviews = 0
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                review = normalize_review(entry, app)
                if review is None:
                    continue
                key = local_review_key(review)
                if key in seen:
                    continue
                seen.add(key)
                collected.append(review)
                page_reviews += 1
                if len(collected) >= per_app:
                    return collected

            if page_reviews == 0:
                break

        return collected

    def _request_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        last_error: Exception | None = None
        self.metrics["source_requests"] += 1

        for attempt in range(1, self.retries + 1):
            self.metrics["source_request_attempts"] += 1
            try:
                response = self.session.get(
                    url,
                    params=params,
                    headers=self.headers,
                    timeout=self.timeout_seconds,
                )
                if response.status_code in {403, 404}:
                    logging.debug("HTTP %s for %s", response.status_code, response.url)
                    self.metrics["source_not_found_responses"] += 1
                    return None
                response.raise_for_status()
                time.sleep(self.sleep_seconds)
                data = response.json()
                self.metrics["source_request_successes"] += 1
                return data
            except (requests.RequestException, json.JSONDecodeError) as exc:
                last_error = exc
                wait = self.sleep_seconds * attempt * 2
                logging.debug("Request failed on attempt %s: %s", attempt, exc)
                time.sleep(wait)

        logging.warning("Giving up on %s: %s", url, last_error)
        self.metrics["source_request_failures"] += 1
        return None


def nested_get(obj: dict[str, Any], path: list[str], default: Any = None) -> Any:
    cur: Any = obj
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    return cur


def normalize_review(entry: dict[str, Any], app: dict[str, Any]) -> dict[str, Any] | None:
    rating = nested_get(entry, ["im:rating", "label"])
    review_text = nested_get(entry, ["content", "label"])

    if rating is None or review_text is None:
        return None

    review_id = nested_get(entry, ["id", "label"])
    user_uri = nested_get(entry, ["author", "uri", "label"])
    if not review_id and user_uri:
        review_id = user_uri.rsplit("/", 1)[-1]

    try:
        rating_int = int(rating)
    except (TypeError, ValueError):
        rating_int = None

    app_version = nested_get(entry, ["im:version", "label"])

    return {
        "review_id": review_id,
        "app_id": app["app_id"],
        "app_name": app["app_name"],
        "country": app["country"],
        "category": app.get("target_category") or app.get("primary_genre"),
        "target_category": app.get("target_category"),
        "primary_genre": app.get("primary_genre"),
        "seller_name": app.get("seller_name"),
        "bundle_id": app.get("bundle_id"),
        "rating": rating_int,
        "title": nested_get(entry, ["title", "label"]),
        "review": review_text,
        "review_text": review_text,
        "review_date": nested_get(entry, ["updated", "label"]),
        "user_name": nested_get(entry, ["author", "name", "label"]),
        "user_uri": user_uri,
        "app_version": app_version,
        "version": app_version,
        "vote_sum": nested_get(entry, ["im:voteSum", "label"]),
        "vote_count": nested_get(entry, ["im:voteCount", "label"]),
        "content_type": nested_get(entry, ["content", "attributes", "type"]),
        "source": "apple_app_store",
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


def local_review_key(review: dict[str, Any]) -> str:
    if review.get("review_id"):
        return f"id:{review['app_id']}:{review['review_id']}"
    return "|".join(
        [
            str(review.get("app_id") or ""),
            str(review.get("user_name") or ""),
            str(review.get("review_date") or ""),
            str(review.get("title") or ""),
            str(review.get("review") or ""),
        ]
    )
