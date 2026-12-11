"""Upload validation, processing orchestration and export."""
from __future__ import annotations

import base64
import binascii
import os
import re
import secrets
import sqlite3
from pathlib import Path

from .. import config as cfg
from ..db import config_map
from ..security import iso, utcnow
from . import answers, audit, extraction, pdf_export, subscriptions

_SAFE = re.compile(r"[^A-Za-z0-9._-]")

MAGIC = {
    b"%PDF": ".pdf",
    b"\xff\xd8\xff": ".jpg",
    b"\x89PNG\r\n\x1a\n": ".png",
}


def validate_upload(filename: str, mime: str, content_b64: str, limit_mb: int) -> bytes:
    if not isinstance(filename, str) or not (1 <= len(filename) <= 200):
        raise ValueError("invalid filename")
    ext = Path(filename).suffix.lower()
    if ext not in cfg.ALLOWED_EXTENSIONS:
        raise ValueError("unsupported file type — upload a PDF, JPG, PNG, TXT or MD file")
    if mime and mime not in cfg.ALLOWED_UPLOAD_TYPES and not mime.startswith("text/"):
        raise ValueError("unsupported MIME type")
    try:
        data = base64.b64decode(content_b64, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise ValueError("file content is not valid base64") from None
    if not data:
        raise ValueError("file is empty")
    if len(data) > limit_mb * 1024 * 1024:
        raise ValueError(f"file exceeds the {limit_mb} MB upload limit")
    if ext == ".txt" or ext == ".md":
        with_decoded = data[:4096]
        if b"\x00" in with_decoded:
            raise ValueError("text file contains binary data")
    else:
        matched = next((label for magic, label in MAGIC.items() if data.startswith(magic)), None)
        if matched and matched != ext:
            raise ValueError("file extension does not match its contents")
        if not matched and not (ext == ".pdf" and data.startswith(b"%PDF")):
            raise ValueError("file signature is invalid or unsupported")
    return data


def safe_filename(filename: str) -> str:
    cleaned = _SAFE.sub("_", os.path.basename(filename)).strip("._") or "upload"
    return cleaned[:120]


def create_document(conn: sqlite3.Connection, user: dict, filename: str, mime: str,
                    title: str, subject: str, data: bytes) -> sqlite3.Row:
    doc_id = "doc_" + secrets.token_hex(10)
    path = cfg.UPLOAD_DIR / f"{doc_id}_{safe_filename(filename)}"
    path.write_bytes(data)
    conn.execute(
        """INSERT INTO documents(id,user_id,title,subject,filename,mime,size_bytes,
                                  status,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,'uploaded',?,?)""",
        (doc_id, user["id"], title[:160], subject[:80], path.name, mime or "application/octet-stream",
         len(data), iso(), iso()),
    )

    return conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()


def extract_document(conn: sqlite3.Connection, doc: sqlite3.Row, user: dict) -> dict:
    """Real extraction step: text -> ordered questions. No answers yet."""
    path = cfg.UPLOAD_DIR / doc["filename"]
    if not path.exists():
        raise FileNotFoundError("uploaded file is missing")
    text, warnings = extraction.extract_text(path, doc["mime"])
    items, split_warnings = extraction.split_questions(text) if text.strip() else ([], [])
    warnings.extend(split_warnings)
    if not items:
        warnings.append("No questions could be extracted. Upload a clearer text-based PDF or a .txt file.")
    conn.execute("DELETE FROM questions WHERE document_id=?", (doc["id"],))
    for index, item in enumerate(items, start=1):
        conn.execute(
            """INSERT INTO questions(id,document_id,user_id,position,text,qtype,marks,
                                      readable,confidence,answer_text,answer_uncertain,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,'',1,?)""",
            ("q_" + secrets.token_hex(9), doc["id"], user["id"], index, item["text"],
             item["qtype"], item["marks"], int(item["readable"]), item["confidence"], iso()),
        )
    conn.execute(
        "UPDATE documents SET status='extracted', question_count=?, updated_at=? WHERE id=?",
        (len(items), iso(), doc["id"]),
    )
    conn.execute(
        "INSERT INTO usage_records(id,user_id,action,detail,created_at) VALUES (?,?,?,?,?)",
        ("use_" + secrets.token_hex(8), user["id"], "extract_document",
         f"doc={doc['id']} questions={len(items)}", iso()),
    )
    audit.log(conn, {"id": user["id"], "role": user["role"]}, "document_extract",
              "document", doc["id"], f"questions={len(items)}")
    return {"status": "extracted", "question_count": len(items), "warnings": warnings}


def generate_answers(conn: sqlite3.Connection, doc: sqlite3.Row, user: dict, force: bool = False) -> dict:
    """Real generation step: drafts for the extracted questions."""
    conf = subscriptions.public_config(conn)
    provider, provider_note = answers.get_provider(conf)
    rows = conn.execute(
        "SELECT * FROM questions WHERE document_id=? ORDER BY position", (doc["id"],)
    ).fetchall()
    warnings = [provider_note] if provider_note else []
    generated = 0
    for row in rows:
        if not force and row["answer_text"]:
            continue
        question = {"text": row["text"], "qtype": row["qtype"], "marks": row["marks"]}
        draft, uncertain = provider.generate(question, doc["subject"])
        conn.execute(
            "UPDATE questions SET answer_text=?, answer_uncertain=?, updated_at=? WHERE id=?",
            (draft if row["readable"] else "", int(uncertain or not row["readable"]), iso(), row["id"]),
        )
        generated += 1
    conn.execute("UPDATE documents SET status='ready', updated_at=? WHERE id=?", (iso(), doc["id"]))
    conn.execute(
        "INSERT INTO usage_records(id,user_id,action,detail,created_at) VALUES (?,?,?,?,?)",
        ("use_" + secrets.token_hex(8), user["id"], "generate_answers",
         f"doc={doc['id']} generated={generated} provider={provider.name}", iso()),
    )
    audit.log(conn, {"id": user["id"], "role": user["role"]}, "answers_generate",
              "document", doc["id"], f"generated={generated} provider={provider.name}")
    return {"status": "ready", "generated": generated, "provider": provider.name, "warnings": warnings}


def regenerate_answer(conn: sqlite3.Connection, question: sqlite3.Row, doc: sqlite3.Row, user: dict) -> dict:
    conf = subscriptions.public_config(conn)
    provider, provider_note = answers.get_provider(conf)
    question_data = {"text": question["text"], "qtype": question["qtype"], "marks": question["marks"]}
    draft, uncertain = provider.generate(question_data, doc["subject"])
    conn.execute(
        "UPDATE questions SET answer_text=?, answer_uncertain=1, updated_at=? WHERE id=?",
        (draft, iso(), question["id"]),
    )
    return {"answer_text": draft, "provider": provider.name, "note": provider_note}


def process_document(conn: sqlite3.Connection, doc: sqlite3.Row, user: dict) -> dict:
    """Compatibility wrapper: extract then generate in one request."""
    extracted = extract_document(conn, doc, user)
    generated = generate_answers(conn, doc, user)
    return {**extracted, **generated}


def export_document(conn: sqlite3.Connection, doc: sqlite3.Row, user: dict) -> sqlite3.Row:
    questions = [dict(row) for row in conn.execute(
        "SELECT * FROM questions WHERE document_id=? ORDER BY position", (doc["id"],)
    )]
    if not questions:
        raise ValueError("there are no questions to export yet")
    export_id = "exp_" + secrets.token_hex(9)
    filename = f"{export_id}.pdf"
    pdf_export.build(dict(doc), questions, cfg.EXPORT_DIR / filename,
                     subscriptions.public_config(conn)["product_name"])
    conn.execute(
        "INSERT INTO exports(id,document_id,user_id,filename,created_at) VALUES (?,?,?,?,?)",
        (export_id, doc["id"], user["id"], filename, iso()),
    )
    conn.execute(
        "INSERT INTO usage_records(id,user_id,action,detail,created_at) VALUES (?,?,?,?,?)",
        ("use_" + secrets.token_hex(8), user["id"], "export_pdf", f"doc={doc['id']}", iso()),
    )

    return conn.execute("SELECT * FROM exports WHERE id=?", (export_id,)).fetchone()
