"""File validation, text extraction and question parsing. Never invents missing questions."""
import re
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

ALLOWED_EXT = {".pdf", ".jpg", ".jpeg", ".png"}
ALLOWED_MIME = {"application/pdf", "image/jpeg", "image/png", "application/octet-stream", ""}

_QNUM = re.compile(r"^\s*(?:q(?:uestion)?\.?\s*)?(\d{1,3})\s*[\.\)]\s*(.+)$", re.I)
_MARKS = re.compile(r"(?:\[\s*)?(\d+(?:\.\d+)?)\s*(?:marks?|m)\b", re.I)


def validate_upload(filename: str, declared_type: str, size_bytes: int, max_mb: int) -> str | None:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        return "Unsupported file type. Upload a PDF, JPG, JPEG or PNG question paper."
    if declared_type not in ALLOWED_MIME:
        return "The declared file type is not supported."
    if size_bytes <= 0:
        return "This file is empty."
    if size_bytes > max_mb * 1024 * 1024:
        return f"This file exceeds the {max_mb} MB upload limit."
    return None


def extract_text(path: str, ext: str) -> tuple[str, list[str]]:
    warnings: list[str] = []
    text = ""
    if ext == ".pdf":
        try:
            reader = PdfReader(path)
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
            if len(text.strip()) < 20:
                warnings.append(
                    "Little selectable text was found. The PDF may contain scanned images; "
                    "OCR is required to read those questions."
                )
        except Exception as exc:  # noqa: BLE001 - report the real cause to the student
            warnings.append(f"PDF text extraction failed: {exc}")
    else:
        try:
            with Image.open(path) as image:
                image.verify()
            warnings.append(
                "Image OCR is not available in this installation. The image could not be read "
                "automatically — add the questions manually or paste the paper's text."
            )
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Invalid image file: {exc}")
    return text, warnings


def classify(text: str) -> str:
    low = text.lower()
    if re.search(r"\([a-d]\)|\boption\b|\bmcq\b|choose the correct", low):
        return "mcq"
    if "fill in the blank" in low or re.search(r"blank\s*_+", low):
        return "fill"
    if "difference" in low or "differentiate" in low or "distinguish" in low:
        return "difference"
    if re.search(r"\bdefine\b|\bdefinition\b", low):
        return "definition"
    if re.search(r"\bexplain\b|\bdescribe\b|\bdiscuss\b|\belaborate\b", low):
        return "long"
    return "short"


def parse_questions(text: str) -> tuple[list[dict], list[str]]:
    """Parse numbered questions in their original order. No question is invented."""
    warnings: list[str] = []
    questions: list[dict] = []
    current: dict | None = None

    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _QNUM.match(line) or re.match(
            r"^\s*question\s+(\d{1,3})\s*[:\-]?\s*(.*)$", line, re.I
        )
        if match:
            number = int(match.group(1))
            body = match.group(2).strip()
            if current is None or number >= current["position"]:
                current = {"position": number, "text": body, "lines": [body] if body else []}
                questions.append(current)
                continue
        if current is not None:
            current["lines"].append(line)

    if not questions:
        warnings.append(
            "No numbered questions were detected. Check the paper's text or add questions manually."
        )

    result = []
    for item in questions:
        body = "\n".join(item["lines"]).strip()
        marks_match = _MARKS.search(body)
        marks = float(marks_match.group(1)) if marks_match else None
        readability = "clear"
        if not body:
            readability = "unreadable"
        elif len(body) < 12:
            readability = "uncertain"
        if readability != "clear":
            warnings.append(f"Question {item['position']} needs review (readability: {readability}).")
        result.append({
            "position": item["position"],
            "text": body,
            "marks": marks,
            "q_type": classify(body),
            "readability": readability,
        })
    return result, warnings
