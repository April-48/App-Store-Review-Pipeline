#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

mkdir -p logs

PYTHON=".venv/bin/python"
DB_LOAD_ENABLED="${DB_LOAD_ENABLED:-1}"
DB_LOAD_SUMMARY="${DB_LOAD_SUMMARY:-outputs/db_load_summary.json}"
DB_BATCH_SIZE="${DB_BATCH_SIZE:-}"

if [[ ! -x "$PYTHON" ]]; then
  echo "Missing .venv. Run setup from README.md first." >&2
  exit 1
fi

"$PYTHON" scripts/collect_reviews.py \
  --append \
  --per-app 50 \
  --max-pages 2 \
  --max-new-reviews 1000 \
  --sleep 0.35

"$PYTHON" scripts/clean_reviews.py

if [[ "$DB_LOAD_ENABLED" != "0" ]]; then
  db_load_cmd=(
    "$PYTHON"
    -m appstore_pipeline.db.load_reviews
    --raw-csv data/raw/apple_reviews_raw.csv
    --clean-csv data/processed/apple_reviews_clean.csv
    --summary-out "$DB_LOAD_SUMMARY"
  )

  if [[ -n "$DB_BATCH_SIZE" ]]; then
    db_load_cmd+=(--batch-size "$DB_BATCH_SIZE")
  fi

  "${db_load_cmd[@]}"
fi

"$PYTHON" scripts/analyze_reviews.py
