#!/usr/bin/env python3
"""Convenience entrypoint so you can run `python gi.py scan reddit --project cycling`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from src.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
