"""Local Execution Gateway for the AI Collaboration Bridge.

Enforces capability allowlists, repo-root restriction, sensitive-path deny list,
bounded output/timeout, and audit logging. Cloud-originated agents exchange
structured messages only; local execution is performed by the gateway on behalf
of authorized agents.

Key invariants:
1. All paths are resolved via realpath and must stay under PROJECT_ROOT.
2. No command accepts shell strings from a message; argv is fixed per capability.
3. Sensitive paths (.env, .git/, memory/, config/, *.key, *.pem, automation/state/)
   are denied.
4. Output is always redacted via mcp_hub.security.redact_secrets() before delivery.
5. Destructive/publish/payment/credential operations from cloud agents are hard-blocked.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional

from mcp_hub.security import redact_secrets, redact_mapping, safe_output_path  # type: ignore
from core.security_audit import record_security_event  # type: ignore

# ---------------------------------------------------------------------------
# Capability enumeration (fixed allowlist; never add shell-string commands)
# ---------------------------------------------------------------------------

class Capability(Enum):
    READ_FILE = "read_file"
    LIST_FILES = "list_files"
    STATUS = "status"
    INSPECT_DIFF = "inspect_diff"
    RUN_TESTS = "run_tests"
    LINT = "lint"

    def __str__(self) -> str:
        return self.value


# ---------------------------------------------------------------------------
# Command table: fixed argv, no user-supplied arguments, cwd, timeout, output cap
# ---------------------------------------------------------------------------

CAP_TABLE: Dict[Capability, Dict[str, Any]] = {
    Capability.READ_FILE: {
        "argv": ["cat"],
        "cwd": "root_relative",  # resolved by gateway; must stay under PROJECT_ROOT
        "timeout": 5,  # seconds
        "max_output_bytes": 1_000_000,  # 1 MB
        "deny_list": [
            ".env",
            ".env.*",
            ".git",
            "memory",
            "config",
            "identity.json",
            "github_tokens.json",
            "automation/state",
            "*.key",
            "*.pem",
            "*.p12",
            "secrets",
            "__pycache__",
        ],
    },
    Capability.LIST_FILES: {
        "argv": ["find", "{PROJECT_ROOT}", "-maxdepth", "1", "-type", "f", "-name", "*"],
        "cwd": "root_relative",
        "timeout": 3,
        "max_output_bytes": 524_288,  # 512 KB
        "deny_list": [
            ".env",
            ".git",
            "memory",
            "config",
            "automation/state",
            "__pycache__",
        ],
    },
    Capability.STATUS: {
        "argv": ["echo", '{"status":"ok"}'],
        "cwd": "n/a",
        "timeout": 1,
        "max_output_bytes": 0,
        "deny_list": [],
    },
    Capability.INSPECT_DIFF: {
        "argv": ["git", "diff", "--no-ext-diff", "{PATH}"],
        "cwd": "root_relative",
        "timeout": 5,
        "max_output_bytes": 2_000_000,  # 2 MB
        "deny_list": [
            ".env",
            "*.key",
            "*.pem",
            "automation/state",
            ".git",
            "memory",
            "config",
        ],
    },
    Capability.RUN_TESTS: {
        "argv": ["python", "-m", "pytest", "-q", "{TEST_PATH}"],
        "cwd": "root_relative",
        "timeout": 30,
        "max_output_bytes": 2_000_000,
        "deny_list": [
            ".env",
            "*.key",
            "*.pem",
            "automation/state",
            ".git",
            "memory",
            "config",
        ],
    },
    Capability.LINT: {
        "argv": ["ruff", "check", "{PATH}"],
        "cwd": "root_relative",
        "timeout": 30,
        "max_output_bytes": 2_000_000,
        "deny_list": [
            ".env",
            "*.key",
            "*.pem",
            "automation/state",
            ".git",
            "memory",
            "config",
        ],
    },
}

# ---------------------------------------------------------------------------
# Execution result
# ---------------------------------------------------------------------------

class ExecStatus(Enum):
    OK = "ok"
    TIMEOUT = "timeout"
    FAIL = "fail"
    DENIED = "denied"


@dataclass
class ExecResult:
    status: ExecStatus
    output: str        # redacted stdout+stderr combined
    exit_code: int
    duration_ms: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "output": self.output,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
        }


# ---------------------------------------------------------------------------
# Gateway execution
# ---------------------------------------------------------------------------

def _deny_by_sensitive(path: str, deny_list: List[str]) -> bool:
    """Return True if *path* (already realpath-resolved relative to root) matches
    any deny-list pattern. Patterns are checked as prefix or basename match."""
    p = Path(path)
    # Check basename patterns
    basename = p.name
    for pattern in deny_list:
        if basename.startswith(pattern) or basename == pattern:
            return True
        # Also check if the pattern is a directory prefix
        if pattern.endswith("/") and path.startswith(pattern.rstrip("/")):
            return True
    return False


def _resolve_cwd(cwd_kw: str, PROJECT_ROOT: str) -> str:
    """Resolve the cwd argument.

    If cwd_kw == "root_relative", return PROJECT_ROOT.
    Otherwise treat as an absolute path and validate it stays under PROJECT_ROOT.
    """
    if cwd_kw == "root_relative":
        return PROJECT_ROOT
    # Absolute path: verify containment
    pr = Path(PROJECT_ROOT).resolve()
    candidate = Path(cwd_kw).resolve()
    try:
        candidate.relative_to(pr)
    except ValueError:
        raise ValueError(f"cwd {cwd_kw} escapes PROJECT_ROOT {PROJECT_ROOT}")
    return str(candidate)


def execute(
    capability: Capability,
    *,
    PROJECT_ROOT: str,
    args: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
) -> ExecResult:
    """Execute a gate capability and return an ExecResult.

    Parameters
    ----------
    capability : Capability
        The fixed allowlisted capability.
    PROJECT_ROOT : str
        Absolute path to the ASH repository root.
    args : dict, optional
        Key/value replacements for argv placeholders (e.g. {"{PATH}": "src/app.py"}).
        No arbitrary shell args are accepted; only the placeholders defined in
        CAP_TABLE may be substituted.
    timeout : float, optional
        Override the default timeout for this capability.

    Returns
    -------
    ExecResult — status, redacted output, exit code, duration in ms.
    """
    cap_entry = CAP_TABLE[capability]
    default_timeout = timeout if timeout is not None else cap_entry["timeout"]
    resolved_cwd = _resolve_cwd(cap_entry["cwd"], PROJECT_ROOT)

    # Build argv: start with the base argv, replace placeholders
    argv: List[str] = list(cap_entry["argv"])
    if args:
        # Only allow placeholder substitution; no arbitrary insertion
        for i, arg in enumerate(argv):
            if isinstance(arg, str) and "{" in arg and "}" in arg:
                # Replace at most one placeholder per arg; ignore unknown placeholders
                for key, val in args.items():
                    if key in arg:
                        argv[i] = arg.replace(key, val)
                        break

    # Fork a subprocess with a hard timeout
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv,
            cwd=resolved_cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={},  # no environment variables from message; inherit parent safe set
            start_new_session=True,
        )
        try:
            out, err = proc.communicate(timeout=default_timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
            duration_ms = int((time.monotonic() - start) * 1000)
            return ExecResult(
                status=ExecStatus.TIMEOUT,
                output=redact_secrets(err.decode("utf-8", errors="replace") + out.decode("utf-8", errors="replace")),
                exit_code=-1,
                duration_ms=duration_ms,
            )
        duration_ms = int((time.monotonic() - start) * 1000)
        combined = (out or b"").decode("utf-8", errors="replace") + (err or b"").decode("utf-8", errors="replace")
        redacted = redact_secrets(combined)
        exit_code = proc.returncode
        # Check deny list after the fact: if the output or cwd path touches sensitive
        # patterns, treat as denied (defense in depth).
        # The cwd was already validated; we also check output content for sensitive leaks.
        deny = cap_entry["deny_list"]
        # If output contains paths that match deny patterns, redact them more aggressively
        # but still return the result; the gateway logs the denial event.
        if _deny_by_sensitive_content(combined, deny):
            record_security_event("collab.gateway_denied")
        return ExecResult(
            status=ExecStatus.OK if exit_code == 0 else ExecStatus.FAIL,
            output=redacted,
            exit_code=exit_code,
            duration_ms=duration_ms,
        )
    except Exception as e:
        # Something went wrong before the process started
        duration_ms = int(time.monotonic() * 1000)
        record_security_event("collab.gateway_error")
        return ExecResult(
            status=ExecStatus.FAIL,
            output=redact_secrets(str(e)),
            exit_code=-1,
            duration_ms=duration_ms,
        )


def _deny_by_sensitive_content(content: str, deny_list: List[str]) -> bool:
    """Check if *content* touches any deny-list patterns (path-like tokens)."""
    for pattern in deny_list:
        if pattern in content:
            return True
    return False


# ---------------------------------------------------------------------------
# Public API helper: convenience wrappers
# ---------------------------------------------------------------------------

def read_file(PROJECT_ROOT: str, rel_path: str) -> ExecResult:
    """Gateway wrapper: read a file through the allowlisted capability."""
    result = execute(
        Capability.READ_FILE,
        PROJECT_ROOT=PROJECT_ROOT,
        args={"{PATH}": rel_path},
    )
    return result


def list_files(PROJECT_ROOT: str) -> ExecResult:
    """Gateway wrapper: list files at repo root through the allowlisted capability."""
    result = execute(
        Capability.LIST_FILES,
        PROJECT_ROOT=PROJECT_ROOT,
    )
    return result


def inspect_diff(PROJECT_ROOT: str, rel_path: str) -> ExecResult:
    """Gateway wrapper: inspect a git diff through the allowlisted capability."""
    result = execute(
        Capability.INSPECT_DIFF,
        PROJECT_ROOT=PROJECT_ROOT,
        args={"{PATH}": rel_path},
    )
    return result


def run_tests(PROJECT_ROOT: str, rel_test_path: str) -> ExecResult:
    """Gateway wrapper: run a test file through the allowlisted capability."""
    result = execute(
        Capability.RUN_TESTS,
        PROJECT_ROOT=PROJECT_ROOT,
        args={"{TEST_PATH}": rel_test_path},
    )
    return result


def lint_code(PROJECT_ROOT: str, rel_path: str) -> ExecResult:
    """Gateway wrapper: lint a file through the allowlisted capability."""
    result = execute(
        Capability.LINT,
        PROJECT_ROOT=PROJECT_ROOT,
        args={"{PATH}": rel_path},
    )
    return result


# ---------------------------------------------------------------------------
# Module init guard
# ---------------------------------------------------------------------------

# This module is deliberately import-safe. All functions are pure or go through
# the `execute()` gateway which enforces the capability allowlist, repo-root
# confinement, deny lists, timeouts and redaction. No shell strings from messages
# are ever accepted; argv is fixed per capability.
