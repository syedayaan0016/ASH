"""Compatibility endpoints preserving the existing frontend's /api contract.

These translate the UI's device API shapes into SQLAlchemy models and services;
all ownership and role checks remain server-side in this adapter.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import secrets
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import ValidationError
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    Announcement, Answer, AuditLog, DocStatus, Document, Export, FreeGrant, Payment,
    PaymentStatus, PlanType, PromoCode, Question, Readability, Refund, Redemption,
    Role, Subscription, SubscriptionStatus, UsageRecord, User,
)
from app.schemas import LoginIn, RegisterIn, UserPatch
from app.security import (
    active_subscription, create_access_token, get_current_user, hash_password,
    require_roles, sign, super_admin_only, admin_only, support_only, utcnow, valid_email,
    verify_password,
)
from app.services import subscription as subs
from app.services.ai import get_provider
from app.services.extraction import extract_text, parse_questions, validate_upload
from app.services.payments import (
    GatewayUnavailable, ProductionRazorpayGateway, SandboxProvider, get_payment_provider,
)
from app.services.pdf import build_revision_pdf
from app.services.audit import log_audit

router = APIRouter()


def _iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _as_bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off", ""}:
            return False
    return bool(value) if value is not None else default


def _user(user: User) -> dict:
    return {
        "id": str(user.id), "email": user.email, "full_name": user.full_name,
        "student_id": user.student_id, "role": user.role.value,
        "is_active": bool(user.is_active), "admin_notes": user.admin_notes or "",
        "created_at": _iso(user.created_at),
    }


def _subscription(db: Session, user_id: int):
    row = active_subscription(db, user_id)
    if row is None:
        return None
    now = utcnow()
    remaining = None if row.expires_at is None else max(0, (_utc(row.expires_at) - now).days)
    return {
        "id": str(row.id), "plan_type": row.plan_type.value, "status": row.status.value,
        "source": row.source, "reason": row.reason or "", "starts_at": _iso(row.starts_at),
        "created_at": _iso(row.created_at), "expires_at": _iso(row.expires_at),
        "lifetime": row.expires_at is None, "days_remaining": remaining,
        "expiring_soon": remaining is not None and remaining <= 7,
    }


def _document(doc: Document) -> dict:
    path = Path(doc.file_path)
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    return {
        "id": str(doc.id), "title": doc.title, "subject": doc.subject,
        "filename": path.name, "size_bytes": size, "status": doc.status.value,
        "question_count": doc.question_count, "created_at": _iso(doc.created_at),
        "updated_at": _iso(doc.created_at),
    }


def _question(question: Question) -> dict:
    answer = question.answer
    readable = question.readability == Readability.clear
    return {
        "id": str(question.id), "position": question.position, "text": question.text,
        "qtype": question.q_type, "marks": float(question.marks or 0),
        "readable": readable, "confidence": 0.95 if readable else 0.25,
        "answer_text": answer.text if answer else "",
        "answer_uncertain": bool(answer.is_uncertain) if answer else True,
        "updated_at": _iso(answer.updated_at if answer else question.document.created_at),
    }


def _owned_document(db: Session, doc_id: int, user_id: int) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None or doc.user_id != user_id:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def _ensure_study_access(db: Session, user: User) -> None:
    if settings.environment.lower() == "production" and active_subscription(db, user.id) is None:
        raise HTTPException(status_code=402, detail="An active subscription is required")


def _read_config(db: Session) -> dict:
    config = subs.get_config(db)
    price = int(config.get("subscription_price_inr", 50))
    gateway = get_payment_provider()
    provider_name = gateway.name
    if provider_name == "none" and settings.environment.lower() != "production":
        provider_name = "sandbox"
    return {
        "product_name": config.get("app_name", "PharmaPrep AI"),
        "price_paise": price * 100, "currency": "INR",
        "duration_days": int(config.get("subscription_duration_days", 90)),
        # The current shipped checkout UI only supports the local sandbox.
        "paid_enabled": _as_bool(config.get("paid_enabled"), True) and settings.environment.lower() != "production",
        "registration_enabled": _as_bool(config.get("registration_open"), True),
        "maintenance_mode": _as_bool(config.get("maintenance_mode"), False),
        "payment_provider": provider_name,
        "upload_limit_mb": int(config.get("max_upload_mb", settings.max_upload_mb)),
        "daily_processing_limit": int(config.get("upload_limit_daily", 20)),
        "support_email": config.get("support_email", "support@pharmaprep.ai"),
        "terms_url": config.get("terms_url", "/terms"),
        "privacy_url": config.get("privacy_url", "/privacy"),
        "brand_accent": "#36A9FF",
    }


def _translate_validation(exc: ValidationError):
    detail = exc.errors()[0].get("msg", "Invalid request") if exc.errors() else "Invalid request"
    raise HTTPException(status_code=400, detail=detail)


@router.get("/config/public")
def public_config(db: Session = Depends(get_db)):
    return _read_config(db)


@router.post("/auth/register")
def register(payload: dict, db: Session = Depends(get_db)):
    try:
        data = RegisterIn(**payload)
    except ValidationError as exc:
        _translate_validation(exc)
    cfg = subs.get_config(db)
    if not _as_bool(cfg.get("registration_open"), True):
        raise HTTPException(status_code=403, detail="Registration is currently closed")
    email = data.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail="An account with this email already exists")
    if data.student_id and db.query(User).filter(User.student_id == data.student_id).first():
        raise HTTPException(status_code=400, detail="This student ID is already registered")
    user = User(email=email, full_name=data.full_name.strip(), student_id=data.student_id,
                password_hash=hash_password(data.password), role=Role.student)
    db.add(user)
    db.flush()
    db.add(UsageRecord(user_id=user.id, action="user.registered"))
    db.commit()
    return {"token": create_access_token(user.id), "user": _user(user)}


@router.post("/auth/login")
def login(payload: dict, db: Session = Depends(get_db)):
    try:
        data = LoginIn(**payload)
    except ValidationError as exc:
        _translate_validation(exc)
    subs.expire_stale(db)
    user = db.query(User).filter(User.email == data.email.lower().strip()).first()
    if user is None or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account suspended")
    user.last_login_at = utcnow()
    db.commit()
    return {"token": create_access_token(user.id), "user": _user(user)}


@router.post("/auth/logout")
def logout(user: User = Depends(get_current_user)):
    # The production token is short-lived JWT; client deletion ends the session.
    return {"ok": True}


@router.get("/auth/me")
def me(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"user": _user(user), "subscription": _subscription(db, user.id)}


@router.patch("/auth/me")
def update_profile(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if "full_name" in payload:
        name = str(payload["full_name"]).strip()
        if not 1 <= len(name) <= 120:
            raise HTTPException(status_code=400, detail="Name must be between 1 and 120 characters")
        user.full_name = name
    if "student_id" in payload:
        student_id = str(payload["student_id"]).strip()[:60] or None
        duplicate = db.query(User).filter(User.student_id == student_id, User.id != user.id).first() if student_id else None
        if duplicate:
            raise HTTPException(status_code=409, detail="This student ID is already registered")
        user.student_id = student_id
    db.commit()
    return {"user": _user(user)}


@router.get("/documents")
def list_documents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Document).filter(Document.user_id == user.id).order_by(Document.created_at.desc()).all()
    return {"documents": [_document(row) for row in rows]}


@router.post("/documents", status_code=201)
def upload_document(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure_study_access(db, user)
    filename = str(payload.get("filename", ""))
    mime = str(payload.get("mime", ""))
    content = payload.get("content_base64", "")
    try:
        raw = base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise HTTPException(status_code=400, detail="File content is not valid base64") from None
    config = subs.get_config(db)
    daily_limit = max(1, int(config.get("upload_limit_daily", 20)))
    day_start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    uploaded_today = db.query(func.count(UsageRecord.id)).filter(
        UsageRecord.user_id == user.id,
        UsageRecord.action == "document.uploaded",
        UsageRecord.created_at >= day_start,
    ).scalar() or 0
    if uploaded_today >= daily_limit:
        raise HTTPException(status_code=429, detail="Daily upload limit reached")
    error = validate_upload(filename, mime, len(raw), int(config.get("max_upload_mb", settings.max_upload_mb)))
    if error:
        raise HTTPException(status_code=400, detail=error)
    try:
        # Validate known file signatures before persisting uploaded data.
        from app.services.documents import validate_upload as validate_bytes
        raw = validate_bytes(filename, mime, content, int(config.get("max_upload_mb", settings.max_upload_mb)))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    ext = Path(filename).suffix.lower()
    target_dir = Path(settings.upload_dir) / str(user.id)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{uuid.uuid4().hex}{ext}"
    target.write_bytes(raw)
    doc = Document(user_id=user.id, title=str(payload.get("title") or Path(filename).stem)[:255],
                   subject=str(payload.get("subject") or "General")[:120], file_path=str(target),
                   mime_type=mime or "application/octet-stream", status=DocStatus.uploaded)
    db.add(doc)
    db.flush()
    db.add(UsageRecord(user_id=user.id, action="document.uploaded", detail=str(doc.id)))
    db.commit()
    return {"document": _document(doc)}


def _extract(db: Session, doc: Document, user: User) -> dict:
    text, warnings = extract_text(doc.file_path, Path(doc.file_path).suffix.lower())
    parsed, parse_warnings = parse_questions(text)
    warnings.extend(parse_warnings)
    for old in list(doc.questions):
        db.delete(old)
    db.flush()
    for item in parsed:
        question = Question(
            document_id=doc.id, position=int(item["position"]), text=item["text"],
            q_type=item["q_type"], marks=item["marks"],
            readability=Readability.clear if item["readability"] == "clear" else Readability.uncertain,
        )
        db.add(question)
    doc.status = DocStatus.processing if parsed else DocStatus.failed
    doc.question_count = len(parsed)
    db.add(UsageRecord(user_id=user.id, action="document.extracted", detail=f"{doc.id}:{len(parsed)}"))
    db.commit()
    return {"status": doc.status.value, "question_count": len(parsed), "warnings": warnings}


@router.post("/documents/{doc_id}/extract")
def extract_document(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure_study_access(db, user)
    doc = _owned_document(db, doc_id, user.id)
    return _extract(db, doc, user)


def _generate(db: Session, doc: Document, user: User, force: bool = False) -> dict:
    provider = get_provider(subs.get_config(db).get("ai_provider"))
    generated = 0
    for q in doc.questions:
        if q.answer and q.answer.text and not force:
            continue
        draft, uncertain = provider.generate({
            "text": q.text, "marks": float(q.marks) if q.marks is not None else None,
            "q_type": q.q_type,
        })
        if q.answer is None:
            q.answer = Answer(text=draft, source="draft", is_uncertain=uncertain)
        else:
            q.answer.text, q.answer.source, q.answer.is_uncertain = draft, "draft", uncertain
        generated += 1
    doc.status = DocStatus.ready
    db.add(UsageRecord(user_id=user.id, action="answers.generated", detail=f"{doc.id}:{generated}"))
    db.commit()
    return {"status": "ready", "generated": generated, "provider": provider.name}


@router.post("/documents/{doc_id}/generate")
def generate_document(doc_id: int, payload: dict | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure_study_access(db, user)
    doc = _owned_document(db, doc_id, user.id)
    if not doc.questions:
        _extract(db, doc, user)
        db.refresh(doc)
    return _generate(db, doc, user, bool((payload or {}).get("force", False)))


@router.post("/documents/{doc_id}/process")
def process_document(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure_study_access(db, user)
    doc = _owned_document(db, doc_id, user.id)
    extracted = _extract(db, doc, user)
    db.refresh(doc)
    generated = _generate(db, doc, user, True)
    return {**extracted, **generated}


@router.get("/documents/{doc_id}")
def get_document(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = _owned_document(db, doc_id, user.id)
    db.refresh(doc)
    return {"document": _document(doc), "questions": [_question(q) for q in doc.questions]}


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = _owned_document(db, doc_id, user.id)
    path = Path(doc.file_path)
    for export in db.query(Export).filter(Export.document_id == doc.id).all():
        Path(export.file_path).unlink(missing_ok=True)
        db.delete(export)
    db.delete(doc)
    db.commit()
    path.unlink(missing_ok=True)
    return {"ok": True}


@router.patch("/questions/{question_id}")
def update_question(question_id: int, payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    question = db.get(Question, question_id)
    if question is None or question.document.user_id != user.id:
        raise HTTPException(status_code=404, detail="Question not found")
    for field in ("text", "q_type"):
        if field in payload:
            setattr(question, field, str(payload[field])[:5000])
    if "marks" in payload:
        question.marks = Decimal(str(payload["marks"]))
    if "answer_text" in payload:
        if question.answer is None:
            question.answer = Answer(text="", source="edited", is_uncertain=True)
        question.answer.text = str(payload["answer_text"])[:20000]
        question.answer.source = "edited"
        question.answer.is_uncertain = bool(payload.get("answer_uncertain", question.answer.is_uncertain))
        db.add(UsageRecord(user_id=user.id, action="answer.edited", detail=str(question.id)))
    db.commit()
    db.refresh(question)
    return {"question": _question(question)}


@router.post("/questions/{question_id}/regenerate")
def regenerate_question(question_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure_study_access(db, user)
    question = db.get(Question, question_id)
    if question is None or question.document.user_id != user.id:
        raise HTTPException(status_code=404, detail="Question not found")
    draft, uncertain = get_provider(subs.get_config(db).get("ai_provider")).generate({
        "text": question.text, "marks": float(question.marks) if question.marks is not None else None,
        "q_type": question.q_type,
    })
    if question.answer is None:
        question.answer = Answer(text=draft, source="draft", is_uncertain=uncertain)
    else:
        question.answer.text, question.answer.source, question.answer.is_uncertain = draft, "draft", uncertain
    db.add(UsageRecord(user_id=user.id, action="answers.generated", detail=str(question.id)))
    db.commit()
    db.refresh(question)
    return {"question": _question(question)}


@router.post("/documents/{doc_id}/export")
def export_document(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure_study_access(db, user)
    doc = _owned_document(db, doc_id, user.id)
    questions = [{"position": q.position, "text": q.text,
                  "marks": float(q.marks) if q.marks is not None else None,
                  "q_type": q.q_type, "answer": q.answer.text if q.answer else "",
                  "answer_uncertain": bool(q.answer.is_uncertain) if q.answer else True}
                 for q in doc.questions]
    pdf = build_revision_pdf(doc.title, doc.subject, questions, include_toc=True)
    export_dir = Path(settings.upload_dir).parent / "exports" / str(user.id)
    export_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.pdf"
    path = export_dir / filename
    path.write_bytes(pdf.getvalue())
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", doc.subject).strip("-_")[:80] or "revision"
    safe_name = f"{slug}-revision.pdf"
    row = Export(document_id=doc.id, user_id=user.id,
                 filename=safe_name, file_path=str(path))
    db.add(row)
    db.add(UsageRecord(user_id=user.id, action="document.exported", detail=str(doc.id)))
    db.commit()
    return Response(content=pdf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{row.filename}"'})


@router.get("/exports")
def list_exports(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Export).filter(Export.user_id == user.id).order_by(Export.created_at.desc()).all()
    return {"exports": [{"id": str(row.id), "document_id": str(row.document_id),
                          "document_title": db.get(Document, row.document_id).title,
                          "filename": row.filename, "created_at": _iso(row.created_at),
                          "download_url": f"/api/exports/{row.id}"} for row in rows]}


@router.get("/exports/{export_id}")
def download_export(export_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(Export, export_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Export not found")
    if not Path(row.file_path).is_file():
        raise HTTPException(status_code=404, detail="Export file is missing")
    return FileResponse(row.file_path, media_type="application/pdf", filename=row.filename)


def _activity_day(value: datetime) -> date:
    return value.astimezone(timezone.utc).date() if value.tzinfo else value.date()


@router.get("/progress")
def progress(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    documents = db.query(Document).filter(Document.user_id == user.id).all()
    questions = (db.query(Question).join(Document).filter(Document.user_id == user.id).all())
    usage = db.query(UsageRecord).filter(UsageRecord.user_id == user.id).all()
    edited = sum(1 for q in questions if q.answer and q.answer.source == "edited" and q.answer.text.strip())
    days = {_activity_day(row.created_at) for row in usage}
    today = utcnow().date()
    cursor = today if today in days else today - timedelta(days=1)
    streak = 0
    while cursor in days:
        streak += 1
        cursor -= timedelta(days=1)
    week = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        count = sum(1 for entry in usage if _activity_day(entry.created_at) == day)
        week.append({"date": day.isoformat(), "activities": count})
    subject_map: dict[str, list] = defaultdict(list)
    for doc in documents:
        subject_map[doc.subject].append(doc)
    subjects = []
    for subject, docs in subject_map.items():
        doc_ids = {doc.id for doc in docs}
        items = [q for q in questions if q.document_id in doc_ids]
        done = sum(1 for q in items if q.answer and q.answer.source == "edited" and q.answer.text.strip())
        subjects.append({"subject": subject, "questions": len(items), "documents": len(docs),
                         "mastery": round(done * 100 / len(items)) if items else 0})
    total = len(questions)
    completion = round(edited * 100 / total) if total else 0
    achievements = [
        {"id": "streak_3", "title": "3-day study streak", "earned": streak >= 3},
        {"id": "streak_7", "title": "7-day study streak", "earned": streak >= 7},
        {"id": "answers_10", "title": "10 answers written", "earned": edited >= 10},
        {"id": "questions_25", "title": "25 questions extracted", "earned": total >= 25},
    ]
    return {"streak": streak, "week": week, "total_questions": total,
            "completed_answers": edited, "completion": completion,
            "subjects": subjects, "achievements": achievements}


@router.get("/subscription")
def my_subscription(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Payment).filter(Payment.user_id == user.id).order_by(Payment.created_at.desc()).all()
    return {"subscription": _subscription(db, user.id), "config": _read_config(db),
            "payments": [{"id": str(row.id), "amount_paise": int(row.amount * 100),
                          "status": row.status.value, "provider": row.provider,
                          "gateway_ref": row.provider_payment_id,
                          "created_at": _iso(row.created_at)} for row in rows]}


@router.post("/subscription/redeem")
def redeem_subscription(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        row = subs.redeem(db, user.id, str(payload.get("code", "")))
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"subscription": _subscription(db, user.id)}


def _payment_mode() -> str:
    gateway = get_payment_provider()
    if gateway.name == "razorpay":
        return "razorpay"
    if settings.environment.lower() != "production":
        return "sandbox"
    raise HTTPException(status_code=503, detail="Payment gateway is not configured")


@router.post("/payments/create-order")
def create_payment_order(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    config = _read_config(db)
    if not config["paid_enabled"]:
        raise HTTPException(status_code=503, detail="Paid subscriptions are not configured")
    mode = _payment_mode()
    if mode == "razorpay":
        # The current frontend has no Razorpay Checkout.js flow yet. Avoid creating
        # a live order that the user cannot complete from this UI.
        raise HTTPException(status_code=503, detail="Live checkout is not enabled in this frontend yet")
    amount_paise = config["price_paise"]
    receipt = f"pp_{user.id}_{uuid.uuid4().hex[:10]}"
    if mode == "sandbox":
        order_id = "sandbox_order_" + uuid.uuid4().hex
    else:  # guarded above until the frontend can complete the gateway flow
        raise HTTPException(status_code=503, detail="Live checkout is not enabled in this frontend yet")
    payment = Payment(user_id=user.id, amount=Decimal(amount_paise) / 100,
                      currency=config["currency"], status=PaymentStatus.created,
                      provider=mode, provider_order_id=order_id)
    db.add(payment)
    db.commit()
    return {"order": {"id": order_id, "mode": mode, "amount_paise": amount_paise,
                       "currency": config["currency"]},
            "config": {"price_paise": amount_paise, "currency": config["currency"],
                       "duration_days": config["duration_days"], "mode": mode}}


@router.post("/payments/sandbox/confirm")
def confirm_sandbox_payment(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if settings.environment.lower() == "production":
        raise HTTPException(status_code=404, detail="Not found")
    order_id = str(payload.get("order_id", ""))
    payment = db.query(Payment).filter_by(provider_order_id=order_id, user_id=user.id,
                                           status=PaymentStatus.created, provider="sandbox").first()
    if payment is None:
        raise HTTPException(status_code=404, detail="Order not found or already processed")
    payment_id = "sandbox_pay_" + uuid.uuid4().hex[:16]
    amount_paise = int(payment.amount * 100)
    signature = SandboxProvider.sign(SandboxProvider.signature_payload(order_id, payment_id, amount_paise))
    return {"payment_id": payment_id, "signature": signature, "amount_paise": amount_paise, "mode": "sandbox"}


@router.post("/payments/verify")
def verify_payment(payload: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    order_id = str(payload.get("order_id", ""))
    payment = db.query(Payment).filter_by(provider_order_id=order_id, user_id=user.id).with_for_update().first()
    if payment is None or payment.status != PaymentStatus.created:
        raise HTTPException(status_code=404, detail="Order not found or already processed")
    payment_id = str(payload.get("payment_id", ""))
    if payment.provider == "sandbox":
        okay, verified_id, reference = SandboxProvider().verify({
            "order_id": order_id, "payment_id": payment_id,
            "amount_paise": int(payment.amount * 100), "signature": payload.get("signature", ""),
        })
    elif payment.provider == "razorpay":
        try:
            okay, verified_id, reference = ProductionRazorpayGateway().verify({
                "order_id": order_id, "payment_id": payment_id,
                "amount_paise": int(payment.amount * 100), "signature": payload.get("signature", ""),
            })
        except Exception as exc:
            db.rollback()
            raise HTTPException(status_code=502, detail=f"Payment verification failed: {exc}") from None
    else:
        raise HTTPException(status_code=400, detail="Unsupported payment provider")
    if not okay:
        payment.status = PaymentStatus.failed
        payment.failure_reason = "Signature or server-side capture verification failed"
        db.commit()
        raise HTTPException(status_code=402, detail="Payment could not be verified")
    payment.status, payment.provider_payment_id = PaymentStatus.captured, verified_id
    payment.failure_reason = ""
    config = subs.get_config(db)
    subscription = subs.activate(db, user.id, PlanType.paid,
        int(config["subscription_duration_days"]), "payment", "Verified payment", payment_id=payment.id)
    db.commit()
    return {"ok": True, "subscription": _subscription(db, user.id), "gateway_ref": reference}


def _admin_config(db: Session) -> dict:
    cfg = subs.get_config(db)
    return {
        **cfg,
        "product_name": cfg.get("app_name", settings.app_name),
        "price_paise": int(cfg.get("subscription_price_inr", 50)) * 100,
        "duration_days": int(cfg.get("subscription_duration_days", 90)),
        "paid_enabled": str(_as_bool(cfg.get("paid_enabled"), True) and settings.environment.lower() != "production").lower(),
        "registration_enabled": str(_as_bool(cfg.get("registration_open"), True)).lower(),
        "maintenance_mode": str(_as_bool(cfg.get("maintenance_mode"), False)).lower(),
        "upload_limit_mb": int(cfg.get("max_upload_mb", settings.max_upload_mb)),
        "payment_provider": cfg.get("payment_provider", _read_config(db)["payment_provider"]),
        "ai_provider": "openai_compatible" if cfg.get("ai_provider") in {"http", "openai_compatible"} else "offline",
        "payment_key_configured": get_payment_provider().name == "razorpay",
        "ai_key_configured": bool(settings.ai_api_key),
        "brand_accent": "#36A9FF",
    }


def _admin_user_row(db: Session, user: User) -> dict:
    return {**_user(user), "subscription": _subscription(db, user.id)}


@router.get("/admin/overview")
def admin_overview(from_date: str | None = Query(default=None, alias="from"),
                   to_date: str | None = Query(default=None, alias="to"),
                   db: Session = Depends(get_db), admin=Depends(support_only)):
    now = utcnow()
    try:
        start = datetime.fromisoformat(from_date).replace(tzinfo=timezone.utc) if from_date else now - timedelta(days=30)
        end = datetime.fromisoformat(to_date).replace(tzinfo=timezone.utc) + timedelta(days=1) if to_date else now + timedelta(seconds=1)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date range") from None
    active = db.query(Subscription).filter(Subscription.status == SubscriptionStatus.active,
        or_(Subscription.expires_at.is_(None), Subscription.expires_at > now))
    captured = db.query(Payment).filter(Payment.status == PaymentStatus.captured)
    scalar = lambda query: int(query.scalar() or 0)
    students = db.query(User).filter(User.role == Role.student)
    counts = {
        "total_users": scalar(students.with_entities(func.count(User.id))),
        "active_subscriptions": scalar(active.with_entities(func.count(func.distinct(Subscription.user_id)))),
        "expired_subscriptions": scalar(db.query(func.count(Subscription.id)).filter(Subscription.status == SubscriptionStatus.expired)),
        "free_subscriptions": scalar(active.filter(Subscription.plan_type.in_([PlanType.free, PlanType.lifetime])).with_entities(func.count(func.distinct(Subscription.user_id)))),
        "paid_subscribers": scalar(active.filter(Subscription.plan_type == PlanType.paid).with_entities(func.count(func.distinct(Subscription.user_id)))),
        "successful_payments": scalar(captured.filter(Payment.created_at >= start, Payment.created_at < end).with_entities(func.count(Payment.id))),
        "failed_payments": scalar(db.query(func.count(Payment.id)).filter(Payment.status == PaymentStatus.failed, Payment.created_at >= start, Payment.created_at < end)),
        "refund_total_paise": int((db.query(func.coalesce(func.sum(Refund.amount), 0)).filter(Refund.created_at >= start, Refund.created_at < end).scalar() or 0) * 100),
        "new_registrations": scalar(students.filter(User.created_at >= start, User.created_at < end).with_entities(func.count(User.id))),
        "ai_operations": scalar(db.query(func.count(UsageRecord.id)).filter(UsageRecord.action == "answers.generated", UsageRecord.created_at >= start, UsageRecord.created_at < end)),
        "exports": scalar(db.query(func.count(UsageRecord.id)).filter(UsageRecord.action == "document.exported", UsageRecord.created_at >= start, UsageRecord.created_at < end)),
        "monthly_revenue_paise": int((captured.filter(Payment.created_at >= start, Payment.created_at < end).with_entities(func.coalesce(func.sum(Payment.amount), 0)).scalar() or 0) * 100),
    }
    # Python-side bucketing works identically on SQLite and PostgreSQL.
    grouped: Counter = Counter()
    for payment in captured.all():
        grouped[payment.created_at.strftime("%Y-%m")] += int(payment.amount * 100)
    signups: Counter = Counter()
    for user in students.filter(User.created_at >= start, User.created_at < end).all():
        signups[user.created_at.date().isoformat()] += 1
    return {"counts": counts,
            "revenue": [{"month": month, "paise": amount} for month, amount in sorted(grouped.items(), reverse=True)[:12]],
            "signups": [{"date": day, "count": count} for day, count in sorted(signups.items())],
            "health": {"status": "ok", "maintenance": bool(subs.get_config(db).get("maintenance_mode", False))}}


@router.get("/admin/users")
def admin_users(q: str = "", role: str = "", status: str = "", limit: int = Query(50, ge=1, le=200),
                offset: int = Query(0, ge=0), db: Session = Depends(get_db), admin=Depends(support_only)):
    query = db.query(User)
    if q:
        pattern = f"%{q}%"
        query = query.filter(or_(User.full_name.ilike(pattern), User.email.ilike(pattern), User.student_id.ilike(pattern)))
    if role:
        try:
            query = query.filter(User.role == Role(role))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid role filter") from None
    if status == "active":
        query = query.filter(User.is_active.is_(True))
    elif status == "suspended":
        query = query.filter(User.is_active.is_(False))
    total = query.count()
    rows = query.order_by(User.created_at.desc()).offset(offset).limit(limit).all()
    return {"users": [_admin_user_row(db, row) for row in rows], "total": total,
            "limit": limit, "offset": offset}


@router.get("/admin/users/{user_id}")
def admin_user_detail(user_id: int, db: Session = Depends(get_db), admin=Depends(support_only)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    rows = db.query(Subscription).filter(Subscription.user_id == user_id).order_by(Subscription.created_at.desc()).all()
    docs = db.query(Document).filter(Document.user_id == user_id).order_by(Document.created_at.desc()).limit(10).all()
    history = db.query(AuditLog).filter(AuditLog.target_id == str(user_id)).order_by(AuditLog.created_at.desc()).limit(10).all()
    return {"user": _user(user), "subscriptions": [{
        "id": str(row.id), "plan_type": row.plan_type.value, "reason": row.reason or "",
        "created_at": _iso(row.created_at), "expires_at": _iso(row.expires_at),
        "active": row.status == SubscriptionStatus.active and (row.expires_at is None or _utc(row.expires_at) > utcnow()),
    } for row in rows], "documents": [_document(row) for row in docs],
        "support_history": [{"action": row.action, "detail": row.details, "created_at": _iso(row.created_at)} for row in history]}


@router.patch("/admin/users/{user_id}")
def admin_patch_user(user_id: int, payload: dict, db: Session = Depends(get_db), admin=Depends(admin_only)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if "role" in payload:
        try:
            new_role = Role(payload["role"])
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid role") from None
        if new_role != user.role and admin.role != Role.super_admin:
            raise HTTPException(status_code=403, detail="Only a Super Admin may change roles")
        if user.role == Role.super_admin and new_role != Role.super_admin and admin.role != Role.super_admin:
            raise HTTPException(status_code=403, detail="Only the Super Admin may change this role")
        user.role = new_role
    if "admin_notes" in payload:
        user.admin_notes = str(payload["admin_notes"])[:2000]
    if "is_active" in payload:
        user.is_active = bool(payload["is_active"])
    if "full_name" in payload:
        user.full_name = str(payload["full_name"]).strip()[:150]
    if "student_id" in payload:
        user.student_id = str(payload["student_id"]).strip()[:60] or None
    log_audit(db, admin.id, "user_update", "user", user.id, payload)
    if "role" in payload:
        log_audit(db, admin.id, "role_change", "user", user.id, {"role": user.role.value})
    db.commit()
    return {"user": _user(user)}


@router.post("/admin/users/{user_id}/grant")
def admin_grant(user_id: int, payload: dict, db: Session = Depends(get_db), admin=Depends(admin_only)):
    days = payload.get("days")
    lifetime = days is None
    try:
        days = None if lifetime else int(days)
        if days is not None and not 1 <= days <= 3650:
            raise ValueError("Grant duration must be between 1 and 3650 days")
        created = subs.grant_free(db, [user_id], None if lifetime else int(days), lifetime,
                                  str(payload.get("reason", "administrative grant")), admin.id)
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if not created:
        raise HTTPException(status_code=404, detail="User not found")
    return {"subscription": _subscription(db, user_id)}


@router.post("/admin/users/{user_id}/extend")
def admin_extend(user_id: int, payload: dict, db: Session = Depends(get_db), admin=Depends(admin_only)):
    try:
        days = int(payload.get("days", 30))
        if not 1 <= days <= 3650:
            raise ValueError("Extension must be between 1 and 3650 days")
        row = subs.extend(db, user_id, days, admin.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if row is None:
        raise HTTPException(status_code=404, detail="No active subscription found")
    return {"subscription": _subscription(db, user_id)}


@router.post("/admin/grants/bulk")
def admin_bulk_grant(payload: dict, db: Session = Depends(get_db), admin=Depends(admin_only)):
    ids = payload.get("user_ids")
    if not isinstance(ids, list) or not ids or len(ids) > 200:
        raise HTTPException(status_code=400, detail="Select between 1 and 200 users")
    days = payload.get("days")
    lifetime = days is None
    try:
        days = None if lifetime else int(days)
        if days is not None and not 1 <= days <= 3650:
            raise ValueError("Grant duration must be between 1 and 3650 days")
        rows = subs.grant_free(db, list(dict.fromkeys(int(uid) for uid in ids)), days,
                               lifetime, str(payload.get("reason", "bulk administrative grant")), admin.id)
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"granted": len(rows)}


@router.get("/admin/grants")
def admin_grants(db: Session = Depends(get_db), admin=Depends(support_only)):
    rows = (db.query(FreeGrant, User).join(User, User.id == FreeGrant.user_id)
            .order_by(FreeGrant.created_at.desc()).limit(200).all())
    return {"grants": [{"id": str(grant.id), "user_id": str(grant.user_id),
                        "full_name": user.full_name, "email": user.email,
                        "days": grant.duration_days, "lifetime": grant.lifetime,
                        "reason": grant.reason, "granted_by": grant.granted_by,
                        "created_at": _iso(grant.created_at)} for grant, user in rows]}


@router.get("/admin/codes")
def admin_codes(db: Session = Depends(get_db), admin=Depends(admin_only)):
    rows = db.query(PromoCode).order_by(PromoCode.created_at.desc()).all()
    return {"codes": [{"code": row.code, "duration_days": row.duration_days,
                        "max_uses": row.max_uses, "uses": row.uses,
                        "expires_at": _iso(row.expires_at), "active": row.is_active,
                        "note": ""} for row in rows]}


@router.post("/admin/codes", status_code=201)
def admin_create_code(payload: dict, db: Session = Depends(get_db), admin=Depends(admin_only)):
    code = str(payload.get("code", "")).strip().upper()
    if len(code) < 4 or len(code) > 40:
        raise HTTPException(status_code=400, detail="Code must be 4–40 characters")
    if db.query(PromoCode).filter(PromoCode.code == code).first():
        raise HTTPException(status_code=409, detail="Code already exists")
    try:
        duration_days = int(payload.get("duration_days", 30))
        max_uses = int(payload.get("max_uses", 10))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Duration and maximum uses must be whole numbers") from None
    if not 1 <= duration_days <= 3650 or not 1 <= max_uses <= 100000:
        raise HTTPException(status_code=400, detail="Duration or maximum uses is outside the allowed range")
    row = PromoCode(code=code, duration_days=duration_days,
                    max_uses=max_uses, discount_percent=100,
                    is_active=True, created_by=admin.id)
    db.add(row)
    log_audit(db, admin.id, "promo.created", "promo", code, {"note": str(payload.get("note", ""))[:200]})
    db.commit()
    return {"code": row.code, "duration_days": row.duration_days, "max_uses": row.max_uses,
            "uses": row.uses, "active": row.is_active, "expires_at": _iso(row.expires_at)}


@router.get("/admin/payments")
def admin_payments(db: Session = Depends(get_db), admin=Depends(support_only)):
    rows = db.query(Payment, User).join(User, User.id == Payment.user_id).order_by(Payment.created_at.desc()).limit(300).all()
    refunds = db.query(Refund).order_by(Refund.created_at.desc()).limit(100).all()
    return {"payments": [{"id": str(pay.id), "user_id": str(pay.user_id),
                           "email": user.email, "full_name": user.full_name,
                           "amount_paise": int(pay.amount * 100), "status": pay.status.value,
                           "provider": pay.provider, "provider_order_id": pay.provider_order_id,
                           "provider_payment_id": pay.provider_payment_id,
                           "gateway_ref": pay.provider_payment_id,
                           "created_at": _iso(pay.created_at)} for pay, user in rows],
            "refunds": [{"id": str(row.id), "payment_id": str(row.payment_id),
                         "amount_paise": int(row.amount * 100), "reason": row.reason,
                         "status": row.status, "created_at": _iso(row.created_at)} for row in refunds]}


@router.post("/admin/payments/{payment_id}/refund")
def admin_refund(payment_id: int, payload: dict, db: Session = Depends(get_db), admin=Depends(admin_only)):
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.status != PaymentStatus.captured:
        raise HTTPException(status_code=400, detail="Only captured payments can be refunded")
    if db.query(Refund).filter(Refund.payment_id == payment.id).first():
        raise HTTPException(status_code=400, detail="This payment has already been refunded")
    reason = str(payload.get("reason", "administrative refund"))[:500]
    status = "manual-review"
    gateway = get_payment_provider()
    if payment.provider == "sandbox" and settings.environment.lower() != "production":
        status = "processed"
        payment.status = PaymentStatus.refunded
    elif gateway.name == "razorpay" and payment.provider == "razorpay":
        try:
            gateway.refund(str(payment.provider_payment_id or ""), float(payment.amount), reason)
            status = "processed"
            payment.status = PaymentStatus.refunded
        except Exception as exc:
            log_audit(db, admin.id, "refund.gateway_failed", "payment", payment.id, {"error": str(exc)[:300]})
    refund = Refund(payment_id=payment.id, amount=payment.amount, reason=reason,
                    status=status, processed_by=admin.id)
    db.add(refund)
    log_audit(db, admin.id, "refund", "payment", payment.id,
              {"amount": float(payment.amount), "status": status, "reason": reason})
    db.commit()
    return {"ok": True, "refund_id": str(refund.id), "status": status}


@router.get("/admin/audit")
def admin_audit(db: Session = Depends(get_db), admin=Depends(support_only)):
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(500).all()
    admin_ids = {row.admin_id for row in rows if row.admin_id is not None}
    roles = {actor.id: actor.role.value for actor in db.query(User).filter(User.id.in_(admin_ids)).all()} if admin_ids else {}
    return {"logs": [{"id": str(row.id), "admin_id": row.admin_id,
                       "actor_id": row.admin_id, "actor_role": roles.get(row.admin_id, "system"), "action": row.action,
                       "target_type": row.target_type, "target_id": row.target_id,
                       "detail": row.details, "details": row.details,
                       "created_at": _iso(row.created_at)} for row in rows]}


@router.get("/admin/config")
def admin_get_config(db: Session = Depends(get_db), admin=Depends(support_only)):
    return {"config": _admin_config(db)}


@router.patch("/admin/config")
def admin_patch_config(payload: dict, db: Session = Depends(get_db), admin=Depends(super_admin_only)):
    source_map = {
        "product_name": "app_name", "duration_days": "subscription_duration_days",
        "upload_limit_mb": "max_upload_mb", "registration_enabled": "registration_open",
    }
    values = {}
    for key, value in payload.items():
        if key == "price_paise":
            try:
                amount = int(value)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Price must be a whole number of paise") from None
            if not 100 <= amount <= 100_000_000:
                raise HTTPException(status_code=400, detail="Price must be between ₹1 and ₹1,000,000")
            if amount % 100:
                raise HTTPException(status_code=400, detail="Price must be set in whole rupees")
            values["subscription_price_inr"] = amount // 100
        elif key == "duration_days":
            try:
                days = int(value)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Duration must be a whole number of days") from None
            if not 1 <= days <= 3650:
                raise HTTPException(status_code=400, detail="Duration must be between 1 and 3650 days")
            values["subscription_duration_days"] = days
        elif key == "upload_limit_mb":
            try:
                limit = int(value)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Upload limit must be a whole number of MB") from None
            if not 1 <= limit <= 50:
                raise HTTPException(status_code=400, detail="Upload limit must be between 1 and 50 MB")
            values["max_upload_mb"] = limit
        elif key == "paid_enabled":
            values["paid_enabled"] = bool(value) if isinstance(value, bool) else str(value).lower() == "true"
        elif key in source_map:
            values[source_map[key]] = _as_bool(value) if key == "registration_enabled" else value
        elif key in {"maintenance_mode", "support_email", "terms_url", "privacy_url", "announcement"}:
            values[key] = _as_bool(value) if key == "maintenance_mode" else value
        elif key == "brand_accent":
            continue
        elif key == "ai_provider":
            provider_name = str(value).strip().lower()
            if provider_name not in {"offline", "openai_compatible", "local-template", "http"}:
                raise HTTPException(status_code=400, detail="Unsupported AI provider")
            values["ai_provider"] = "http" if provider_name in {"http", "openai_compatible"} else "local-template"
        elif key == "payment_provider":
            provider_name = str(value).strip().lower()
            if provider_name not in {"sandbox", "razorpay"}:
                raise HTTPException(status_code=400, detail="Unsupported payment provider")
            values["payment_provider"] = provider_name
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported setting: {key}")
    result = subs.set_config(db, values, admin.id) if values else subs.get_config(db)
    return {"config": _admin_config(db)}


@router.get("/admin/announcements")
def announcements(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Announcement).filter(Announcement.is_active.is_(True)).order_by(Announcement.created_at.desc()).limit(5).all()
    return {"announcements": [{"id": str(row.id), "title": row.title,
                                "body": row.body, "active": True,
                                "created_at": _iso(row.created_at)} for row in rows]}


@router.post("/admin/announcements", status_code=201)
def create_announcement(payload: dict, db: Session = Depends(get_db), admin=Depends(admin_only)):
    title, body = str(payload.get("title", "")).strip(), str(payload.get("body", "")).strip()
    if not title or not body:
        raise HTTPException(status_code=400, detail="Title and body are required")
    row = Announcement(title=title[:200], body=body[:5000], is_active=True, created_by=admin.id)
    db.add(row)
    db.flush()
    log_audit(db, admin.id, "announcement.created", "announcement", row.id, {"title": title})
    db.commit()
    return {"id": str(row.id)}
