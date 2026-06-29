#!/usr/bin/env python3
"""Backward-compatible CLI wrapper for App Store review analysis."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from appstore_pipeline.analyze_cli import main


if __name__ == "__main__":
    raise SystemExit(main())
