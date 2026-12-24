"""ASH Design Intelligence.

A lightweight, dependency-free design review layer shared by ASH and TITAN.
It turns the reviewed guidance of Hallmark, Impeccable and Unslop into
deterministic, offline checks over HTML and CSS, with a scored report.

Nothing here executes scanned code, calls a model or touches the network.
"""

from core.design_intel.lint import (
    DEFAULT_MAX_FILES,
    MAX_FILE_BYTES,
    SCAN_SUFFIXES,
    Finding,
    Report,
    lint_paths,
    lint_text,
)
from core.design_intel.rules import RULES, SEVERITIES, Rule

__all__ = [
    "DEFAULT_MAX_FILES",
    "MAX_FILE_BYTES",
    "RULES",
    "SCAN_SUFFIXES",
    "SEVERITIES",
    "Finding",
    "Report",
    "Rule",
    "lint_paths",
    "lint_text",
]
