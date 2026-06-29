#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

mkdir -p logs

if [[ ! -x ".venv/bin/python" ]]; then
  echo "Missing .venv. Run setup from README.md first." >&2
  exit 1
fi

".venv/bin/python" scripts/collect_reviews.py \
  --append \
  --per-app 50 \
  --max-pages 2 \
  --max-new-reviews 1000 \
  --sleep 0.35

".venv/bin/python" scripts/clean_reviews.py
".venv/bin/python" scripts/analyze_reviews.py
