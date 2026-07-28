"""Collection orchestration for App Store reviews."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from tqdm import tqdm

from appstore_pipeline.apple_api import AppleAppStoreClient
from appstore_pipeline.models import CollectionConfig, CollectionResult
from appstore_pipeline.storage import (
    load_app_seeds,
    read_jsonl,
    review_dedupe_key,
    write_json,
    write_jsonl,
    write_reviews_csv,
)


class ReviewCollector:
    """Coordinates app resolution, review fetching, dedupe, and persistence."""

    def __init__(
        self,
        *,
        config: CollectionConfig,
        client: AppleAppStoreClient | None = None,
    ) -> None:
        self.config = config
        self.client = client or AppleAppStoreClient(
            timeout_seconds=config.timeout_seconds,
            sleep_seconds=config.sleep_seconds,
        )

    def run(self) -> CollectionResult:
        run_started_at = datetime.now(timezone.utc)
        seeds = load_app_seeds(self.config.app_seed_path)
        if not seeds:
            raise ValueError(f"No app seeds found in {self.config.app_seed_path}")

        existing_reviews = (
            read_jsonl(self.config.review_output_path) if self.config.append else []
        )
        all_reviews = list(existing_reviews)
        new_reviews: list[dict[str, Any]] = []
        global_seen = {review_dedupe_key(review) for review in existing_reviews}

        if self.config.append:
            logging.info(
                "Append mode enabled. Loaded %s existing reviews from %s",
                len(existing_reviews),
                self.config.review_output_path,
            )

        apps = self._resolve_apps(seeds)
        metadata_records = self._merge_app_metadata(
            existing_records=read_jsonl(self.config.metadata_output_path),
            current_records=apps,
        )
        write_jsonl(self.config.metadata_output_path, metadata_records)
        logging.info(
            "Resolved %s unique apps. Metadata cache size=%s path=%s",
            len(apps),
            len(metadata_records),
            self.config.metadata_output_path,
        )

        for app in tqdm(apps, desc="Collect reviews"):
            if self._reached_run_limit(all_reviews, new_reviews):
                break

            app_reviews = self.client.fetch_reviews_for_app(
                app=app,
                country=str(app.get("country") or self.config.country),
                per_app=self.config.per_app,
                max_pages=self.config.max_pages,
            )

            added = self._append_new_reviews(
                app_reviews=app_reviews,
                global_seen=global_seen,
                all_reviews=all_reviews,
                new_reviews=new_reviews,
            )
            logging.info(
                "%s (%s): added_new=%s total=%s",
                app["app_name"],
                app["app_id"],
                added,
                len(all_reviews),
            )

        write_jsonl(self.config.review_output_path, all_reviews)
        write_reviews_csv(self.config.raw_csv_output_path, all_reviews)
        source_metrics = self._source_metrics()
        result = CollectionResult(
            run_started_at=run_started_at,
            run_finished_at=datetime.now(timezone.utc),
            mode="append" if self.config.append else "fresh",
            country=self.config.country,
            apps_requested=len(seeds),
            apps_resolved=len(apps),
            existing_reviews_before_run=len(existing_reviews),
            new_reviews_this_run=len(new_reviews),
            total_reviews_after_run=len(all_reviews),
            target_reviews=self.config.target_reviews,
            max_new_reviews=self.config.max_new_reviews,
            per_app=self.config.per_app,
            max_pages=self.config.max_pages,
            output=self.config.review_output_path,
            raw_csv_output=self.config.raw_csv_output_path,
            metadata_output=self.config.metadata_output_path,
            **source_metrics,
        )
        write_json(self.config.state_output_path, result.to_dict())

        logging.info(
            "Saved %s total reviews to %s and %s; new this run=%s; state=%s",
            len(all_reviews),
            self.config.review_output_path,
            self.config.raw_csv_output_path,
            len(new_reviews),
            self.config.state_output_path,
        )
        self._warn_if_fresh_run_under_target(total_reviews=len(all_reviews))
        return result

    def _source_metrics(self) -> dict[str, int]:
        default_metrics = {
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
        metrics = getattr(self.client, "metrics", {})
        return {
            key: int(metrics.get(key, value))
            for key, value in default_metrics.items()
        }

    def _resolve_apps(self, seeds: list[Any]) -> list[dict[str, Any]]:
        logging.info(
            "Resolving %s app seeds. Default country=%s",
            len(seeds),
            self.config.country,
        )
        apps: list[dict[str, Any]] = []
        seen_app_ids: set[str] = set()
        cache = self._load_app_metadata_cache()
        cache_hits = 0
        api_hits = 0

        for seed in tqdm(seeds, desc="Resolve apps"):
            app = None if self.config.refresh_metadata else self._get_cached_app(seed, cache)
            if app is not None:
                cache_hits += 1
            else:
                app = self.client.resolve_app(seed, self._seed_country(seed))
                if app is not None:
                    api_hits += 1
            if app is None:
                continue
            app = self._apply_seed_overrides(app, seed)
            app_id = str(app["app_id"])
            if app_id in seen_app_ids:
                continue
            apps.append(app)
            seen_app_ids.add(app_id)

        logging.info("App metadata resolved from cache=%s api=%s", cache_hits, api_hits)
        return apps

    def _load_app_metadata_cache(self) -> dict[str, dict[str, Any]]:
        cached_records = read_jsonl(self.config.metadata_output_path)
        cache: dict[str, dict[str, Any]] = {}
        for app in cached_records:
            for key in self._app_cache_keys(app):
                cache[key] = app
        if cache:
            logging.info(
                "Loaded %s cached app metadata keys from %s",
                len(cache),
                self.config.metadata_output_path,
            )
        return cache

    def _get_cached_app(
        self,
        seed: Any,
        cache: dict[str, dict[str, Any]],
    ) -> dict[str, Any] | None:
        for key in self._seed_cache_keys(seed):
            if key in cache:
                return cache[key]
        return None

    def _seed_cache_keys(self, seed: Any) -> list[str]:
        country = self._seed_country(seed)
        keys = [self._cache_key("term", country, seed.term)]
        if seed.app_id:
            keys.append(self._cache_key("id", country, seed.app_id))
        return keys

    def _app_cache_keys(self, app: dict[str, Any]) -> list[str]:
        keys: list[str] = []
        country = str(app.get("country") or self.config.country).lower()
        if app.get("seed_term"):
            keys.append(self._cache_key("term", country, str(app["seed_term"])))
        if app.get("app_id"):
            keys.append(self._cache_key("id", country, str(app["app_id"])))
        return keys

    def _seed_country(self, seed: Any) -> str:
        return str(getattr(seed, "country", "") or self.config.country).lower()

    def _apply_seed_overrides(self, app: dict[str, Any], seed: Any) -> dict[str, Any]:
        updated = dict(app)
        updated["seed_term"] = getattr(seed, "term", app.get("seed_term"))
        updated["country"] = self._seed_country(seed)
        if getattr(seed, "target_category", ""):
            updated["target_category"] = seed.target_category
        return updated

    def _cache_key(self, kind: str, country: str, value: str) -> str:
        normalized = value.strip().lower()
        return f"{kind}:{country.lower()}:{normalized}"

    def _merge_app_metadata(
        self,
        *,
        existing_records: list[dict[str, Any]],
        current_records: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {}
        for app in existing_records + current_records:
            key = self._metadata_record_key(app)
            if key:
                merged[key] = app
        return sorted(
            merged.values(),
            key=lambda app: (
                str(app.get("country") or ""),
                str(app.get("app_id") or ""),
                str(app.get("seed_term") or ""),
            ),
        )

    def _metadata_record_key(self, app: dict[str, Any]) -> str:
        country = str(app.get("country") or self.config.country).lower()
        app_id = str(app.get("app_id") or "").strip().lower()
        seed_term = str(app.get("seed_term") or "").strip().lower()
        identity = app_id or seed_term
        return f"{country}:{identity}" if identity else ""

    def _append_new_reviews(
        self,
        *,
        app_reviews: list[dict[str, Any]],
        global_seen: set[str],
        all_reviews: list[dict[str, Any]],
        new_reviews: list[dict[str, Any]],
    ) -> int:
        added = 0
        for review in app_reviews:
            key = review_dedupe_key(review)
            if key in global_seen:
                continue
            global_seen.add(key)
            all_reviews.append(review)
            new_reviews.append(review)
            added += 1
            if self._reached_run_limit(all_reviews, new_reviews):
                break
        return added

    def _reached_run_limit(
        self,
        all_reviews: list[dict[str, Any]],
        new_reviews: list[dict[str, Any]],
    ) -> bool:
        if self.config.append:
            return (
                self.config.max_new_reviews is not None
                and len(new_reviews) >= self.config.max_new_reviews
            )
        return len(all_reviews) >= self.config.target_reviews

    def _warn_if_fresh_run_under_target(self, *, total_reviews: int) -> None:
        if self.config.append or total_reviews >= self.config.target_reviews:
            return
        logging.warning(
            "Collected fewer reviews than target. Try increasing --per-app, adding apps, "
            "or running another country. target=%s actual=%s",
            self.config.target_reviews,
            total_reviews,
        )


def run_collection(config: CollectionConfig) -> CollectionResult:
    return ReviewCollector(config=config).run()
