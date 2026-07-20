"""Filesystem storage helpers for seeds, JSONL data, CSV exports, and run state."""

from __future__ import annotations

import csv
import json
import logging
from pathlib import Path
from typing import Any

from appstore_pipeline.models import AppSeed


DELIVERY_REVIEW_COLUMNS = [
    "app_name",
    "app_id",
    "category",
    "country",
    "review_id",
    "rating",
    "title",
    "review_text",
    "review_date",
    "version",
    "user_name",
    "source",
    "collected_at",
]


def load_app_seeds(path: str) -> list[AppSeed]:
    in_path = Path(path)
    if in_path.suffix.lower() in {".yaml", ".yml"}:
        return load_app_seeds_yaml(path)
    return load_app_seeds_csv(path)


def load_app_seeds_csv(path: str) -> list[AppSeed]:
    seeds: list[AppSeed] = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            term = (row.get("term") or row.get("app_name") or "").strip()
            if not term:
                continue
            seeds.append(
                AppSeed(
                    term=term,
                    target_category=(
                        row.get("target_category") or row.get("category") or ""
                    ).strip(),
                    app_id=(row.get("app_id") or "").strip(),
                    country=(row.get("country") or "").strip().lower(),
                )
            )
    return seeds


def load_app_seeds_yaml(path: str) -> list[AppSeed]:
    raw_apps = read_apps_yaml(path)
    seeds: list[AppSeed] = []
    for row in raw_apps:
        term = str(row.get("app_name") or row.get("term") or "").strip()
        if not term:
            continue
        seeds.append(
            AppSeed(
                term=term,
                target_category=str(
                    row.get("category") or row.get("target_category") or ""
                ).strip(),
                app_id=str(row.get("app_id") or "").strip(),
                country=str(row.get("country") or "").strip().lower(),
            )
        )
    return seeds


def read_apps_yaml(path: str) -> list[dict[str, Any]]:
    try:
        import yaml  # type: ignore

        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        apps = data.get("apps", []) if isinstance(data, dict) else []
        return [app for app in apps if isinstance(app, dict)]
    except ModuleNotFoundError:
        return read_apps_yaml_simple(path)


def read_apps_yaml_simple(path: str) -> list[dict[str, Any]]:
    apps: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    with open(path, encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped == "apps:":
                continue
            if stripped.startswith("- "):
                if current:
                    apps.append(current)
                current = {}
                stripped = stripped[2:].strip()
                if not stripped:
                    continue
            if current is None or ":" not in stripped:
                continue
            key, value = stripped.split(":", 1)
            current[key.strip()] = parse_simple_yaml_scalar(value.strip())

    if current:
        apps.append(current)
    return apps


def parse_simple_yaml_scalar(value: str) -> str:
    if not value:
        return ""
    if value[0:1] == value[-1:] and value[0:1] in {"'", '"'}:
        return value[1:-1]
    return value


def read_jsonl(path: str) -> list[dict[str, Any]]:
    in_path = Path(path)
    if not in_path.exists():
        return []

    records: list[dict[str, Any]] = []
    with in_path.open("r", encoding="utf-8") as f:
        for line_number, line in enumerate(f, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except json.JSONDecodeError:
                logging.warning("Skipping invalid JSON on %s:%s", path, line_number)
                continue
            if isinstance(record, dict):
                records.append(record)
    return records


def read_json_records(path: str) -> list[dict[str, Any]]:
    in_path = Path(path)
    if in_path.suffix.lower() != ".json":
        return read_jsonl(path)
    if not in_path.exists():
        return []

    with in_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, list):
        return [record for record in data if isinstance(record, dict)]
    if isinstance(data, dict) and isinstance(data.get("reviews"), list):
        return [record for record in data["reviews"] if isinstance(record, dict)]
    raise ValueError(f"Expected a JSON array or reviews list in {path}.")


def write_jsonl(path: str, records: list[dict[str, Any]]) -> None:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_reviews_csv(path: str, records: list[dict[str, Any]]) -> None:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=DELIVERY_REVIEW_COLUMNS)
        writer.writeheader()
        for record in records:
            writer.writerow(to_delivery_review_record(record))


def to_delivery_review_record(record: dict[str, Any]) -> dict[str, Any]:
    category = (
        record.get("category")
        or record.get("target_category")
        or record.get("primary_genre")
        or ""
    )
    review_text = record.get("review_text")
    if review_text is None:
        review_text = record.get("review")
    version = record.get("version")
    if version is None:
        version = record.get("app_version")

    return {
        "app_name": record.get("app_name") or "",
        "app_id": record.get("app_id") or "",
        "category": category,
        "country": record.get("country") or "",
        "review_id": record.get("review_id") or "",
        "rating": record.get("rating") or "",
        "title": record.get("title") or "",
        "review_text": review_text or "",
        "review_date": record.get("review_date") or "",
        "version": version or "",
        "user_name": record.get("user_name") or "",
        "source": record.get("source") or "apple_app_store",
        "collected_at": record.get("collected_at") or "",
    }


def write_json(path: str, record: dict[str, Any]) -> None:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def ensure_parent(path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)


def review_dedupe_key(review: dict[str, Any]) -> str:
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
