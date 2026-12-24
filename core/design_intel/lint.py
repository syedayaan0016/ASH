"""Deterministic, offline design review for ASH frontends.

Scans HTML and CSS text for the anti-slop and accessibility patterns catalogued
in :mod:`core.design_intel.rules`. It never executes scanned code, never
fetches anything and writes nothing: it is safe to run on untrusted files.

Resource bounds: files are capped at MAX_FILE_BYTES, scans at max_files, and
individual CSS constructs (keyframes, gradients, declarations) are bounded so
malformed input cannot cause quadratic processing.
"""
from __future__ import annotations

import os
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

from core.design_intel.rules import RULES, SEVERITIES

SCAN_SUFFIXES = (".html", ".htm", ".css")
SKIP_DIRS = frozenset({
    ".git", "node_modules", "build", "dist", "__pycache__", "archive",
    ".pytest_cache", ".ruff_cache", ".gradle", "graphify-out",
})
MAX_FILE_BYTES = 512 * 1024
DEFAULT_MAX_FILES = 200
_MAX_KEYFRAMES_CHARS = 8192
_KEYFRAME_TOTAL_BUDGET = 256 * 1024   # below MAX_FILE_BYTES so it can bind
_MAX_GRADIENT_CHARS = 4096
_MAX_DECLARATION_CHARS = 256

SEVERITY_WEIGHT = {"error": 10, "warning": 3, "info": 1}
_SEVERITY_RANK = {name: rank for rank, name in enumerate(SEVERITIES)}


@dataclass(frozen=True)
class Finding:
    rule: str
    message: str
    path: str
    line: int
    snippet: str = ""

    @property
    def severity(self) -> str:
        return RULES[self.rule].severity if self.rule in RULES else "info"

    @property
    def source(self) -> str:
        return RULES[self.rule].source if self.rule in RULES else ""

    def to_dict(self):
        return {
            "rule": self.rule, "severity": self.severity, "message": self.message,
            "path": self.path, "line": self.line, "snippet": self.snippet,
            "source": self.source,
        }

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where}: {self.severity} [{self.rule}] {self.message}"


@dataclass
class Report:
    findings: list = field(default_factory=list)
    files_scanned: int = 0
    files_skipped: int = 0
    truncated: bool = False
    total_findings: int = 0
    _score: int | None = None

    def counts(self) -> dict:
        result = {name: 0 for name in SEVERITIES}
        for finding in self.findings:
            result[finding.severity] = result.get(finding.severity, 0) + 1
        return result

    @property
    def score(self) -> int:
        if self._score is not None:
            return self._score
        penalty = sum(SEVERITY_WEIGHT.get(f.severity, 1) for f in self.findings)
        return max(0, 100 - penalty)

    @property
    def grade(self) -> str:
        score = self.score
        for grade, floor in (("A", 90), ("B", 80), ("C", 70), ("D", 60)):
            if score >= floor:
                return grade
        return "F"

    def to_dict(self):
        return {
            "score": self.score, "grade": self.grade,
            "files_scanned": self.files_scanned,
            "files_skipped": self.files_skipped,
            "truncated": self.truncated,
            "total_findings": self.total_findings,
            "counts": self.counts(),
            "findings": [f.to_dict() for f in self.findings],
        }


# --------------------------------------------------------------------- helpers

class _Source:
    """Line/snippet lookup for one text document (O(log lines) per finding)."""

    __slots__ = ("_newlines", "path", "text")

    def __init__(self, text: str, path: str):
        self.text = text
        self.path = path
        self._newlines = [i for i, ch in enumerate(text) if ch == "\n"]

    def line_of(self, index: int) -> int:
        return bisect_right(self._newlines, index) + 1

    def snippet(self, index: int, limit: int = 140) -> str:
        line = bisect_right(self._newlines, index)
        start = self._newlines[line - 1] + 1 if line else 0
        end = self._newlines[line] if line < len(self._newlines) else len(self.text)
        # Skip at most 256 leading blanks, then copy only `limit` characters:
        # a single long line with many findings must stay linear.
        scan = start
        while scan < end and scan - start < 256 and self.text[scan] in " \t":
            scan += 1
        return self.text[scan:min(end, scan + limit)].strip()

    def finding(self, rule: str, index: int, message: str | None = None) -> Finding:
        return Finding(
            rule=rule,
            message=message or RULES[rule].title,
            path=self.path,
            line=self.line_of(index),
            snippet=self.snippet(index),
        )


def _iter_hex_colors(value: str):
    for match in re.finditer(r"#[0-9a-fA-F]{6}\b", value):
        yield match.group(0).lower()


_PURPLE = {"#8b5cf6", "#a855f7", "#7c3aed", "#9333ea", "#6366f1", "#818cf8"}
_BLUE = {"#3b82f6", "#06b6d4", "#0ea5e9", "#22d3ee", "#2563eb", "#60a5fa"}

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2b50\u2705\u2714\u2699\u26a0]"
)

_LAYOUT_PROPERTY = re.compile(r"(?<![\w-])(?:width|height|top|left|right|bottom|margin|padding)(?![\w-])")

_INTERACTIVE_TAGS = {"a", "button", "input", "select", "textarea", "summary", "details"}
_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})

_DECLARATION_100VW = re.compile(
    r"(?:width|min-width|max-width|margin|padding|left|right)\s*:\s*"
    + r"[^;{}]{0," + str(_MAX_DECLARATION_CHARS) + r"}\b100vw\b"
)
_RULE_BLOCK = re.compile(r"\{([^{}]{0,4096})\}")
_ACTIVE_BACKDROP = re.compile(r"(?<![\w-])(?:-webkit-)?backdrop-filter\s*:\s*(?!none\b)")


def _alpha_value(raw: str) -> float:
    raw = raw.strip()
    try:
        return float(raw[:-1]) / 100 if raw.endswith("%") else float(raw)
    except ValueError:
        return 1.0


def _opaque_background(value: str) -> bool:
    """True when a background declaration resolves to a flat opaque colour.

    Gradients, images and colours with an alpha below 1 are treated as
    translucent surfaces; only the last background declaration (the one the
    cascade keeps) is judged.
    """
    value = re.sub(r"url\([^)]*\)", "", value)
    if "gradient(" in value:
        return False
    if re.search(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-fA-F])", value):
        return True
    if re.search(r"\b(?:white|black)\b", value):
        return True
    for match in re.finditer(r"\b(rgba?|hsla?)\(([^)]*)\)", value):
        function, args = match.group(1), match.group(2)
        alpha = 1.0
        if "/" in args:                       # modern rgb(… / a), hsl(… / a)
            alpha = _alpha_value(args.split("/", 1)[1])
        elif function in {"rgba", "hsla"}:    # legacy rgba(…, a)
            parts = args.rsplit(",", 1)
            if len(parts) == 2:
                alpha = _alpha_value(parts[1])
        if alpha < 1.0:
            continue
        return True
    return False


# ------------------------------------------------------------------- HTML scan

class _HTMLScan(HTMLParser):
    def __init__(self, source: _Source):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.findings: list[Finding] = []
        # Depth counters replace repeated any() scans over open-tag stacks.
        self.card_stack: list[tuple[str, bool]] = []
        self.card_depth = 0
        self.heading_levels: list[tuple[int, int]] = []
        self.has_interactive = False
        self.label_targets: set[str] = set()
        self._unnamed_inputs: list[tuple[str, Finding]] = []
        self._text_capture: list[tuple[str, bool]] = []   # (tag, icon context)
        self._icon_depth = 0
        self._offset = [0]

    # -- location ----------------------------------------------------------
    def feed(self, data):  # type: ignore[override]
        self._offset = [0]
        for line in data.split("\n"):
            self._offset.append(self._offset[-1] + len(line) + 1)
        super().feed(data)

    def _add(self, rule: str, line: int, message: str | None = None) -> Finding:
        start = self._offset[min(line - 1, len(self._offset) - 1)]
        finding = self.source.finding(rule, start, message)
        self.findings.append(finding)
        return finding

    # -- hooks -------------------------------------------------------------
    def handle_starttag(self, tag, attrs):
        attrs = {k.lower(): (v if v is not None else "") for k, v in attrs}
        line = self.getpos()[0]
        classes = set(attrs.get("class", "").split())

        if tag in _INTERACTIVE_TAGS:
            self.has_interactive = True
        if tag == "html" and "lang" not in attrs:
            self._add("html-missing-lang", line)
        if tag == "img":
            if "alt" not in attrs:
                self._add("img-missing-alt", line)
            src = attrs.get("src", "").strip()
            if not src or src == "#" or "placeholder" in src.lower():
                self._add("placeholder-asset", line)
        if tag == "label":
            target = attrs.get("for", "").strip()
            if target:
                self.label_targets.add(target)
        if tag == "input":
            kind = attrs.get("type", "text").lower()
            # Hidden inputs are not in the accessibility tree and need no name.
            is_hidden = "hidden" in attrs or attrs.get("aria-hidden") == "true"
            if not is_hidden and kind not in {"hidden", "submit", "button", "reset", "image"}:
                # A bare id is not an accessible name; require a real <label for>,
                # ARIA attribute or title (last-resort accname).
                named = attrs.get("aria-label") or attrs.get("aria-labelledby") or attrs.get("title")
                if not named:
                    finding = self._add("input-missing-label", line)
                    self._unnamed_inputs.append((attrs.get("id", "").strip(), finding))
        if (tag in {"div", "span"} and "onclick" in attrs
                and ("role" not in attrs or "tabindex" not in attrs)):
            self._add("click-without-role", line)
        if re.fullmatch(r"h[1-6]", tag):
            level = int(tag[1])
            self.heading_levels.append((level, line))

        is_card = "card" in classes or "glass-card" in classes
        if is_card and self.card_depth:
            self._add("card-in-card", line)
        if tag in _VOID_TAGS:
            return
        self.card_stack.append((tag, is_card))
        if is_card:
            self.card_depth += 1
        icon_context = (
            bool(classes & {"icon", "icons"})
            or tag in {"button", "a"}
            or self._icon_depth > 0
        )
        self._text_capture.append((tag, icon_context))
        if icon_context:
            self._icon_depth += 1

    def handle_endtag(self, tag):
        if tag in _VOID_TAGS:
            return
        while self.card_stack:
            open_tag, was_card = self.card_stack.pop()
            if was_card:
                self.card_depth -= 1
            if open_tag == tag:
                break
        while self._text_capture:
            open_tag, was_icon = self._text_capture.pop()
            if was_icon:
                self._icon_depth -= 1
            if open_tag == tag:
                break

    def handle_data(self, data):
        if not self._text_capture:
            return
        _, icon_context = self._text_capture[-1]
        if icon_context and _EMOJI.search(data):
            self._add("emoji-icon", self.getpos()[0])

    def resolve_labels(self):
        """Drop input findings whose id is targeted by a <label for> anywhere."""
        if not self.label_targets or not self._unnamed_inputs:
            return
        drop = {
            id(finding) for input_id, finding in self._unnamed_inputs
            if input_id and input_id in self.label_targets
        }
        if drop:
            self.findings = [f for f in self.findings if id(f) not in drop]


# -------------------------------------------------------------------- CSS scan

def _scan_css(text: str, path: str, project: dict) -> list[Finding]:
    source = _Source(text, path)
    findings: list[Finding] = []

    for match in re.finditer(r"transition(?:-property)?\s*:\s*all\b", text):
        findings.append(source.finding("transition-all", match.start()))

    for match in re.finditer(r"transition(?:-property)?\s*:\s*([^;}\n]+)", text):
        if _LAYOUT_PROPERTY.search(match.group(1)):
            findings.append(source.finding("layout-animation", match.start()))

    # Bounded @keyframes scan: each block is capped at _MAX_KEYFRAMES_CHARS and
    # a total budget across blocks, so unterminated/nested blocks stay linear.
    pos = 0
    budget = _KEYFRAME_TOTAL_BUDGET
    while budget > 0:
        start = text.find("@keyframes", pos)
        if start < 0:
            break
        body_start = start + len("@keyframes")
        header = re.match(r"\s*[\w-]+\s*\{", text[body_start:body_start + 256])
        if header is None:
            pos = body_start
            continue
        body_start += header.end()
        limit = min(len(text), body_start + _MAX_KEYFRAMES_CHARS)
        end = text.find("}", body_start, limit)
        # Charge the whole span the cursor consumes, not just the prefix up to
        # the first brace, so the budget also binds for many tiny blocks.
        consumed = (end + 1 if end >= 0 else limit) - start
        budget -= consumed
        if end < 0:
            pos = body_start
            continue
        if _LAYOUT_PROPERTY.search(text[body_start:end]):
            findings.append(source.finding(
                "layout-animation", start,
                "Keyframes animate a layout property (width, height, top, left, margin, padding)"))
        pos = end + 1

    for match in re.finditer(r"overflow-x\s*:\s*hidden", text):
        findings.append(source.finding("overflow-x-hidden", match.start()))

    for match in _DECLARATION_100VW.finditer(text):
        findings.append(source.finding("viewport-width", match.start()))

    # Bounded gradient scan: a missing ')' cannot scan past _MAX_GRADIENT_CHARS.
    pos = 0
    while True:
        start = text.find("linear-gradient(", pos)
        if start < 0:
            break
        args_start = start + len("linear-gradient(")
        pos = start + 1
        end = text.find(")", args_start, args_start + _MAX_GRADIENT_CHARS)
        if end < 0:
            continue
        colors = set(_iter_hex_colors(text[args_start:end]))
        if colors & _PURPLE and colors & _BLUE:
            findings.append(source.finding("reflexive-gradient", start))

    # ASH Liquid Glass: a blur backdrop needs a translucent surface.
    for match in _RULE_BLOCK.finditer(text):
        block = match.group(1)
        if not _ACTIVE_BACKDROP.search(block):
            continue
        bgs = list(re.finditer(r"\bbackground(?:-color)?\s*:\s*([^;}]+)", block))
        # Judge the last declaration: that is the one the cascade keeps.
        if bgs and _opaque_background(bgs[-1].group(1)):
            findings.append(source.finding("glass-opaque-background", match.start()))

    if re.search(r"transition|animation", text):
        project["animated"] = project.get("animated") or (path, 1)
    if "prefers-reduced-motion" in text:
        project["reduced_motion"] = True
    if ":focus-visible" in text:
        project["focus_visible"] = True

    for match in re.finditer(r"(?:^|\})\s*body\s*(?:,[^{]*)?\{([^}]*)\}", text):
        size = re.search(r"font-size\s*:\s*(\d+(?:\.\d+)?)px", match.group(1))
        if size and float(size.group(1)) < 16:
            findings.append(source.finding(
                "body-type-small", match.start(1),
                f"Body font-size is {size.group(1)}px; use 16px or more"))

    return findings


# ------------------------------------------------------------------ public API

def _iter_files(paths, max_files: int, state: dict | None = None):
    """Lazily yield up to max_files distinct HTML/CSS paths.

    ``os.walk`` lists one directory at a time (sorted for determinism), never a
    whole tree; ``state["truncated"]`` is set when a further distinct candidate
    exists beyond the cap. Symlinked directories are not followed, so a link
    cycle cannot hang the scan on older Pythons.
    """
    seen: set[Path] = set()
    count = 0

    def take(candidate: Path):
        nonlocal count
        resolved = candidate.resolve()
        if resolved in seen:
            return None
        if count >= max_files:
            if state is not None:
                state["truncated"] = True
            return None
        seen.add(resolved)
        count += 1
        return candidate

    for raw in paths:
        path = Path(raw)
        if path.is_file():
            taken = take(path)
            if taken is not None:
                yield taken
        elif path.is_dir():
            for root, dirs, files in os.walk(path):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                for name in sorted(files):
                    candidate = Path(root) / name
                    if candidate.suffix.lower() not in SCAN_SUFFIXES:
                        continue
                    taken = take(candidate)
                    if taken is None:
                        if state is not None and state.get("truncated"):
                            return
                        continue
                    yield taken


def lint_text(text: str, path: str = "<text>", project: dict | None = None) -> list[Finding]:
    """Lint one HTML or CSS document and return its findings.

    ``project`` is an optional mutable dict used by :func:`lint_paths` to
    collect project-level flags; no global state is kept between scans.
    Text longer than MAX_FILE_BYTES is rejected rather than scanned unbounded.
    """
    if len(text) > MAX_FILE_BYTES:
        raise ValueError(f"text is larger than MAX_FILE_BYTES ({MAX_FILE_BYTES})")
    flags = {} if project is None else project
    if path.lower().endswith((".html", ".htm")):
        parser = _HTMLScan(_Source(text, path))
        parser.feed(text)
        parser.close()
        parser.resolve_labels()
        findings = parser.findings
        previous = 0
        for level, line in parser.heading_levels:
            if previous and level > previous + 1:
                findings.append(Finding(
                    "heading-skip", RULES["heading-skip"].title, path, line,
                    f"h{previous} followed by h{level}",
                ))
            previous = level
        if parser.has_interactive:
            flags.setdefault("interactive", (path, 1))
        return findings

    findings = _scan_css(text, path, flags)
    return findings


def lint_paths(paths, min_severity: str = "info", max_files: int = DEFAULT_MAX_FILES) -> Report:
    """Scan files or directories and return a scored :class:`Report`."""
    if min_severity not in _SEVERITY_RANK:
        raise ValueError(f"unknown severity {min_severity!r}")
    report = Report()
    state = {"truncated": False}
    flags: dict = {}
    threshold = _SEVERITY_RANK[min_severity]

    for path in _iter_files(paths, max_files, state):
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                report.files_skipped += 1
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            report.files_skipped += 1
            continue
        report.files_scanned += 1
        report.findings.extend(lint_text(text, str(path), flags))

    if flags.get("animated") and not flags.get("reduced_motion"):
        path, line = flags["animated"]
        report.findings.append(Finding(
            "reduced-motion-missing", RULES["reduced-motion-missing"].title, path, line,
            "Transitions/animations exist but no prefers-reduced-motion fallback was found",
        ))
    if flags.get("interactive") and not flags.get("focus_visible"):
        path, line = flags["interactive"]
        report.findings.append(Finding(
            "focus-visible-missing", RULES["focus-visible-missing"].title, path, line,
            "Interactive elements exist but no :focus-visible style was found",
        ))

    # Score the full scan before applying the reporting filter, so --min-severity
    # never inflates the grade.
    report.total_findings = len(report.findings)
    report._score = report.score
    report.truncated = state["truncated"]
    report.findings = [f for f in report.findings if _SEVERITY_RANK[f.severity] >= threshold]
    report.findings.sort(key=lambda f: (_SEVERITY_RANK[f.severity] * -1, f.path, f.line))
    return report


__all__ = [
    "DEFAULT_MAX_FILES",
    "MAX_FILE_BYTES",
    "SCAN_SUFFIXES",
    "Finding",
    "Report",
    "lint_paths",
    "lint_text",
]
