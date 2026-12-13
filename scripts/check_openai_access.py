#!/usr/bin/env python3
"""Verify OpenAI API access without ever printing the key.

Reads OPENAI_API_KEY from the environment or the project .env (gitignored).
Dry-run is the default and makes no network request. `--live` performs one
minimal, non-billable GET /v1/models connectivity check.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv  # noqa: E402
import requests  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")
TIMEOUT = 12


def configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="Make a minimal GET /v1/models connectivity check")
    args = parser.parse_args()

    if not configured():
        print("OPENAI_API_KEY: NOT CONFIGURED")
        print("Add it to .env (mode 600, gitignored): OPENAI_API_KEY=...")
        return 2

    print("OPENAI_API_KEY: configured (value never displayed)")
    if not args.live:
        print("Dry run: no network request made. Use --live for /v1/models check.")
        return 0

    try:
        response = requests.get(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY'].strip()}"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        print(f"Connectivity: FAILED ({type(error).__name__})")
        return 1
    if response.status_code >= 400:
        print(f"Connectivity: FAILED (HTTP {response.status_code})")
        return 1
    try:
        count = len((response.json() or {}).get("data", []))
    except ValueError:
        count = 0
    print(f"Connectivity: OK (HTTP {response.status_code}, {count} models visible)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
