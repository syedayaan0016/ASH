"""CLI: python -m core.design_intel [paths...] [--json] [--strict]."""
from __future__ import annotations

import argparse
import json
import sys

from core.design_intel.lint import DEFAULT_MAX_FILES, lint_paths
from core.design_intel.rules import RULES, SEVERITIES


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m core.design_intel",
        description="Offline design review for HTML and CSS (anti-slop + accessibility).",
    )
    parser.add_argument("paths", nargs="*", default=["."],
                        help="files or directories to scan (default: current directory)")
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    parser.add_argument("--min-severity", choices=SEVERITIES, default="info")
    parser.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES)
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when any error-severity finding is reported")
    parser.add_argument("--rules", action="store_true", help="list the rule catalogue and exit")
    args = parser.parse_args(argv)

    if args.rules:
        for rule in RULES.values():
            print(f"{rule.severity:7} {rule.id:24} {rule.title}  [{rule.source}]")
        return 0

    report = lint_paths(args.paths or ["."], min_severity=args.min_severity,
                        max_files=args.max_files)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        counts = report.counts()
        print(f"ASH design review: {report.files_scanned} files scanned, "
              f"score {report.score}/100 (grade {report.grade})")
        for finding in report.findings:
            print(f"  {finding}")
        if report.truncated:
            print(f"  (truncated: file cap {args.max_files} reached; use --max-files to raise it)")
        print(f"{counts['error']} errors, {counts['warning']} warnings, {counts['info']} info")
    if args.strict and report.counts()["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
