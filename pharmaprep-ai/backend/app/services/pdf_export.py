"""Small stdlib PDF writer for the on-device build (A4, contents and page numbers)."""
from __future__ import annotations

import re
from pathlib import Path


def _text(value) -> str:
    value = str(value or "").encode("latin-1", "replace").decode("latin-1")
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(value: str, width: int = 92) -> list[str]:
    cleaned = re.sub(r"\s+", " ", str(value or "")).strip()
    if not cleaned:
        return [""]
    words = cleaned.split(" ")
    lines, line = [], ""
    for word in words:
        if line and len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        lines.append(line)
    return lines


def _make_pdf(pages: list[list[str]]) -> bytes:
    objects: list[bytes] = []
    page_ids = [4 + 2 * index for index in range(len(pages))]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for index, lines in enumerate(pages):
        page_id, stream_id = page_ids[index], page_ids[index] + 1
        commands = ["BT", "/F1 10 Tf", "48 800 Td", "13 TL"]
        for line in lines[:56]:
            commands.extend([f"({_text(line)}) Tj", "T*"])
        commands.extend(["ET", "BT", "/F1 8 Tf", "280 24 Td", f"(Page {index + 1}) Tj", "ET"])
        stream = "\n".join(commands).encode("latin-1", "replace")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>".encode())
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    result = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(result))
        result.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        result.extend(f"{offset:010d} 00000 n \n".encode())
    result.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(result)


def build(document: dict, questions: list[dict], destination: Path, product: str) -> Path:
    lines = [product, "", str(document.get("title", "Revision document")),
             f"Subject: {document.get('subject', 'General')}", "", "Contents"]
    for question in questions:
        lines.extend(_wrap(f"Q{question.get('position', question.get('number', '?'))}. {question.get('text', '')}"))
    lines.append("")
    for question in questions:
        position = question.get("position", question.get("number", "?"))
        marks = question.get("marks")
        lines.extend(_wrap(f"Question {position} [{marks if marks is not None else '—'} marks]: {question.get('text', '')}"))
        lines.extend(_wrap(question.get("answer_text", question.get("answer", "[Answer not yet written]"))))
        if question.get("answer_uncertain"):
            lines.append("Draft outline — verify before use.")
        lines.append("")
    pages = [lines[index:index + 56] for index in range(0, max(len(lines), 1), 56)]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(_make_pdf(pages))
    return destination
