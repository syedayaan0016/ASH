"""Dependency-light document extraction and conservative question parsing."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

ALLOWED_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".txt", ".md"}
ALLOWED_MIME = {"application/pdf", "image/jpeg", "image/png", "text/plain", "text/markdown", "application/octet-stream", ""}
_QNUM = re.compile(r"^\s*(?:q(?:uestion)?\.?\s*)?(\d{1,3})\s*[.)]\s*(.*)$", re.I)
_QWORD = re.compile(r"^\s*question\s+(\d{1,3})\s*[:.)-]?\s*(.*)$", re.I)
_MARKS = re.compile(r"(?:\[\s*)?(\d+(?:\.\d+)?)\s*(?:marks?|m)\b", re.I)


def validate_upload(filename: str, declared_type: str, size_bytes: int, max_mb: int) -> str | None:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        return "Unsupported file type. Upload a PDF, JPG, JPEG, PNG, TXT or MD file."
    if declared_type not in ALLOWED_MIME and not declared_type.startswith("text/"):
        return "The declared file type is not supported."
    if size_bytes <= 0:
        return "This file is empty."
    if size_bytes > max_mb * 1024 * 1024:
        return f"This file exceeds the {max_mb} MB upload limit."
    return None


def _classify(text: str) -> str:
    low = text.lower()
    if re.search(r"\([a-d]\)|\boption\b|\bmcq\b|choose the correct", low):
        return "mcq"
    if "fill in the blank" in low or re.search(r"_{2,}", low):
        return "fill_blank"
    if any(word in low for word in ("difference", "differentiate", "distinguish")):
        return "difference"
    if "define" in low or "definition" in low:
        return "definition"
    if any(word in low for word in ("explain", "describe", "discuss", "elaborate")):
        return "explanatory"
    return "short"


def split_questions(text: str) -> tuple[list[dict], list[str]]:
    questions: list[dict] = []
    warnings: list[str] = []
    current: dict | None = None
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _QNUM.match(line) or _QWORD.match(line)
        if match:
            number, body = int(match.group(1)), match.group(2).strip()
            if current is None or number >= current["number"]:
                current = {"number": number, "lines": [body] if body else []}
                questions.append(current)
                continue
        if current is not None:
            current["lines"].append(line)
    result = []
    for item in questions:
        body = "\n".join(item["lines"]).strip()
        match = _MARKS.search(body)
        marks = float(match.group(1)) if match else 2.0
        readable = len(re.sub(r"[^\w]", "", body)) >= 5
        result.append({"number": item["number"], "text": body, "marks": marks,
                       "qtype": _classify(body), "readable": readable,
                       "confidence": 0.95 if readable else 0.2})
        if not readable:
            warnings.append(f"Question {item['number']} needs manual review.")
    if not result:
        warnings.append("No numbered questions were detected. Check the text or add questions manually.")
    return result, warnings


def extract_text(path: str | Path, mime_or_ext: str) -> tuple[str, list[str]]:
    file_path = Path(path)
    ext = file_path.suffix.lower() if mime_or_ext.startswith(".") else file_path.suffix.lower()
    warnings: list[str] = []
    if ext in {".txt", ".md"}:
        try:
            return file_path.read_text(encoding="utf-8-sig"), warnings
        except UnicodeDecodeError:
            return file_path.read_text(encoding="utf-8", errors="replace"), ["Some text could not be decoded cleanly."]
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(file_path))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
            if not text.strip():
                warnings.append("No selectable text found; scanned PDF pages need OCR or manual entry.")
            return text, warnings
        except ImportError:
            return "", ["PDF text extraction is unavailable in this on-device build; paste the questions or use a text file."]
        except Exception as exc:
            return "", [f"PDF extraction failed: {exc}"]
    tesseract = shutil.which("tesseract")
    if tesseract:
        try:
            result = subprocess.run(
                [tesseract, str(file_path), "stdout"], capture_output=True,
                text=True, timeout=30, check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout, warnings
            warnings.append("OCR found no readable text; review the image or add questions manually.")
        except (OSError, subprocess.TimeoutExpired):
            warnings.append("OCR did not finish within 30 seconds; add the questions manually.")
        return "", warnings
    return "", ["Image OCR needs the optional Tesseract binary on PATH; add or paste the questions manually."]


# Compatibility alias for newer FastAPI router drafts.
def parse_questions(text: str):
    items, warnings = split_questions(text)
    return ([{"position": q["number"], "text": q["text"], "marks": q["marks"],
              "q_type": q["qtype"], "readability": "clear" if q["readable"] else "unreadable"}
             for q in items], warnings)
