"""CLI: python -m shared.skills "<task description>" [--limit N] [--json]."""
from __future__ import annotations

import argparse
import json
import sys

from shared.skills import match_skills


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m shared.skills",
        description="Rank load-on-demand skills for a task (model-free, offline).",
    )
    parser.add_argument("query", nargs="+", help="task description")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    matched = match_skills(" ".join(args.query), limit=args.limit)
    if args.json:
        print(json.dumps([skill.to_dict() for skill in matched], indent=2))
    else:
        if not matched:
            print("no matching skill")
        for skill in matched:
            print(f"{skill.id:22} {skill.name}  [{skill.license}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
