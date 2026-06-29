#!/usr/bin/env python3
"""CLI wrapper for Apple App Store review cleaning."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from appstore_pipeline.clean_cli import main


if __name__ == "__main__":
    raise SystemExit(main())
