"""Upload, extraction review, editing, regeneration and PDF export — strictly per-user."""
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.config import settings
from app.database import get_db
from app.models import Answer, DocStatus, Document, Question, UsageRecord
from app.schemas import (
    AnswerOut, AnswerPatch, DocumentDetailOut, DocumentOut, ExtractOut, QuestionOut, QuestionPatch,
)
from app.security import get_current_user, require_study_access
from app.services.ai import get_provider
from app.services.extraction import extract_text, parse_questions, validate_upload
from app.services.pdf import build_revision_pdf
from app.services.subscription import get_config

router = APIRouter(prefix="/documents", tags=["documents"])


class ManualQuestion(BaseModel):
    text: str = Field(min_length=3, max_length=5000)
    marks: float | None = None
    q_type: str = "short"


def _owned(db, doc_id: int, user_id: int) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None or doc.user_id != user_id:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def _qout(question: Question) -> QuestionOut:
    return QuestionOut(
        id=question.id, position=question.position, text=question.text,
        q_type=question.q_type, marks=question.marks, readability=question.readability,
        answer=AnswerOut.model_validate(question.answer) if question.answer else None,
    )


@router.post("/upload", response_model=ExtractOut, status_code=201)
async def upload(
    file: UploadFile = File(...),
    subject: str = Form("General"),
    db=Depends(get_db),
    user=Depends(require_study_access),
):
    content = await file.read()
    cfg = get_config(db)
    error = validate_upload(file.filename or "", file.content_type or "", len(content),
                            int(cfg.get("max_upload_mb", settings.max_upload_mb)))
    if error:
        raise HTTPException(status_code=400, detail=error)
    daily = int(cfg.get("upload_limit_daily", 20))
    from datetime import datetime, timedelta, timezone
    since = datetime.now(timezone.utc) - timedelta(days=1)
    used = db.query(UsageRecord).filter(
        UsageRecord.user_id == user.id, UsageRecord.action == "document.uploaded",
        UsageRecord.created_at >= since,
    ).count()
    if used >= daily:
        raise HTTPException(status_code=429, detail="Daily upload limit reached")

    ext = Path(file.filename or "").suffix.lower()
    dest_dir = Path(settings.upload_dir) / str(user.id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{uuid.uuid4().hex}{ext}"
    dest.write_bytes(content)

    doc = Document(
        user_id=user.id, title=(file.filename or "Question paper")[:255],
        subject=subject[:120], file_path=str(dest), mime_type=file.content_type or "",
        status=DocStatus.processing,
    )
    db.add(doc)
    db.flush()
    db.add(UsageRecord(user_id=user.id, action="document.uploaded", detail=str(doc.id)))
    db.commit()

    text, warnings = extract_text(str(dest), ext)
    parsed, parse_warnings = parse_questions(text)
    warnings.extend(parse_warnings)
    provider = get_provider()
    try:
        for item in parsed:
            question = Question(
                document_id=doc.id, position=item["position"], text=item["text"],
                q_type=item["q_type"], marks=item["marks"], readability=item["readability"],
            )
            db.add(question)
            db.flush()
            draft, uncertain = provider.generate(item)
            db.add(Answer(question_id=question.id, text=draft,
                          source="draft", is_uncertain=uncertain))
        db.add(UsageRecord(user_id=user.id, action="answers.generated", detail=str(doc.id)))
        doc.status = DocStatus.ready
        doc.question_count = len(parsed)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        doc = db.get(Document, doc.id)
        doc.status = DocStatus.failed
        doc.error_message = str(exc)[:500]
        db.commit()
        raise HTTPException(status_code=502, detail=f"Processing failed: {exc}")
    return ExtractOut(document=DocumentOut.model_validate(doc),
                      questions=[_qout(q) for q in db.get(Document, doc.id).questions],
                      warnings=warnings)


@router.get("", response_model=list[DocumentOut])
def list_documents(db=Depends(get_db), user=Depends(get_current_user)):
    rows = (
        db.query(Document).filter(Document.user_id == user.id)
        .order_by(Document.created_at.desc()).all()
    )
    return [DocumentOut.model_validate(row) for row in rows]


@router.get("/{doc_id}", response_model=DocumentDetailOut)
def get_document(doc_id: int, db=Depends(get_db), user=Depends(get_current_user)):
    doc = _owned(db, doc_id, user.id)
    return DocumentDetailOut(
        **DocumentOut.model_validate(doc).model_dump(),
        questions=[_qout(q) for q in doc.questions],
    )


@router.post("/{doc_id}/questions", response_model=QuestionOut, status_code=201)
def add_question(doc_id: int, payload: ManualQuestion, db=Depends(get_db), user=Depends(get_current_user)):
    doc = _owned(db, doc_id, user.id)
    position = max((q.position for q in doc.questions), default=0) + 1
    q = Question(document_id=doc.id, position=position, text=payload.text.strip(),
                 q_type=payload.q_type, marks=payload.marks, readability="clear")
    db.add(q)
    db.flush()
    db.add(Answer(question_id=q.id, text="", source="draft", is_uncertain=True))
    doc.question_count += 1
    db.commit()
    return _qout(q)


@router.patch("/{doc_id}/questions/{question_id}", response_model=QuestionOut)
def patch_question(doc_id: int, question_id: int, payload: QuestionPatch,
                   db=Depends(get_db), user=Depends(get_current_user)):
    doc = _owned(db, doc_id, user.id)
    q = db.get(Question, question_id)
    if q is None or q.document_id != doc.id:
        raise HTTPException(status_code=404, detail="Question not found")
    for field in ("text", "marks", "q_type"):
        value = getattr(payload, field)
        if value is not None:
            setattr(q, field, value)
    db.commit()
    return _qout(q)


@router.patch("/{doc_id}/questions/{question_id}/answer", response_model=AnswerOut)
def patch_answer(doc_id: int, question_id: int, payload: AnswerPatch,
                 db=Depends(get_db), user=Depends(get_current_user)):
    doc = _owned(db, doc_id, user.id)
    q = db.get(Question, question_id)
    if q is None or q.document_id != doc.id:
        raise HTTPException(status_code=404, detail="Question not found")
    answer = q.answer
    if answer is None:
        answer = Answer(question_id=q.id, text="", source="draft", is_uncertain=True)
        db.add(answer)
    answer.text = payload.text
    answer.source = "edited"
    db.add(UsageRecord(user_id=user.id, action="answer.edited", detail=str(q.id)))
    db.commit()
    return AnswerOut.model_validate(answer)


@router.post("/{doc_id}/questions/{question_id}/regenerate", response_model=AnswerOut)
def regenerate(doc_id: int, question_id: int, db=Depends(get_db),
               user=Depends(require_study_access)):
    doc = _owned(db, doc_id, user.id)
    q = db.get(Question, question_id)
    if q is None or q.document_id != doc.id:
        raise HTTPException(status_code=404, detail="Question not found")
    draft, uncertain = get_provider().generate({
        "text": q.text, "marks": float(q.marks) if q.marks is not None else None, "q_type": q.q_type,
    })
    answer = q.answer
    if answer is None:
        answer = Answer(question_id=q.id)
        db.add(answer)
    answer.text = draft
    answer.source = "draft"
    answer.is_uncertain = uncertain
    db.add(UsageRecord(user_id=user.id, action="answer.generated", detail=str(q.id)))
    db.commit()
    return AnswerOut.model_validate(answer)


@router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: int, db=Depends(get_db), user=Depends(get_current_user)):
    doc = _owned(db, doc_id, user.id)
    path = Path(doc.file_path)
    db.delete(doc)
    db.commit()
    if path.exists():
        path.unlink(missing_ok=True)
    return None


@router.get("/{doc_id}/export")
def export_pdf(doc_id: int, db=Depends(get_db), user=Depends(get_current_user)):
    doc = _owned(db, doc_id, user.id)
    questions = [{
        "position": q.position, "text": q.text,
        "marks": float(q.marks) if q.marks is not None else None,
        "q_type": q.q_type, "answer": q.answer.text if q.answer else "",
    } for q in doc.questions]
    pdf = build_revision_pdf(doc.title, doc.subject, questions, include_toc=True)
    db.add(UsageRecord(user_id=user.id, action="document.exported", detail=str(doc.id)))
    db.commit()
    filename = f"{doc.subject.replace(' ', '-')}-revision.pdf".encode("ascii", "ignore").decode()
    return Response(content=pdf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
