"""Relational schema for users, subscriptions, payments, documents, answers and audit."""
from datetime import datetime, timezone
from enum import Enum as PyEnum

from sqlalchemy import (
    Boolean, Column, DateTime, Enum as SAEnum, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Role(str, PyEnum):
    student = "student"
    support_admin = "support_admin"
    admin = "admin"
    super_admin = "super_admin"


class PlanType(str, PyEnum):
    paid = "paid"
    free = "free"
    lifetime = "lifetime"


class SubscriptionStatus(str, PyEnum):
    active = "active"
    expired = "expired"
    revoked = "revoked"


class PaymentStatus(str, PyEnum):
    created = "created"
    authorized = "authorized"
    captured = "captured"
    failed = "failed"
    refunded = "refunded"


class DocStatus(str, PyEnum):
    uploaded = "uploaded"
    processing = "processing"
    ready = "ready"
    failed = "failed"


class Readability(str, PyEnum):
    clear = "clear"
    uncertain = "uncertain"
    unreadable = "unreadable"


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    full_name = Column(String(150), nullable=False)
    student_id = Column(String(60), unique=True, nullable=True, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(SAEnum(Role), default=Role.student, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    admin_notes = Column(Text, default="")


class Subscription(Base):
    __tablename__ = "subscriptions"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    plan_type = Column(SAEnum(PlanType), default=PlanType.paid, nullable=False)
    status = Column(SAEnum(SubscriptionStatus), default=SubscriptionStatus.active, nullable=False)
    starts_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)  # NULL = lifetime
    source = Column(String(40), default="payment")  # payment | grant | code | renewal | bootstrap
    reason = Column(Text, default="")
    granted_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    payment_id = Column(Integer, ForeignKey("payments.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Payment(Base):
    __tablename__ = "payments"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id"), nullable=True)
    provider = Column(String(40), default="none")
    provider_order_id = Column(String(120), unique=True, index=True, nullable=False)
    provider_payment_id = Column(String(120), nullable=True)
    amount = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(8), default="INR", nullable=False)
    status = Column(SAEnum(PaymentStatus), default=PaymentStatus.created, nullable=False)
    webhook_event_id = Column(String(160), unique=True, nullable=True)
    failure_reason = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class Refund(Base):
    __tablename__ = "refunds"
    id = Column(Integer, primary_key=True, index=True)
    payment_id = Column(Integer, ForeignKey("payments.id"), nullable=False)
    amount = Column(Numeric(10, 2), nullable=False)
    reason = Column(Text, default="")
    status = Column(String(30), default="pending")
    processed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class PromoCode(Base):
    __tablename__ = "promo_codes"
    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(40), unique=True, index=True, nullable=False)
    discount_percent = Column(Integer, default=100, nullable=False)
    duration_days = Column(Integer, default=90, nullable=False)
    max_uses = Column(Integer, default=1, nullable=False)
    uses = Column(Integer, default=0, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class FreeGrant(Base):
    __tablename__ = "free_grants"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    duration_days = Column(Integer, nullable=True)
    lifetime = Column(Boolean, default=False, nullable=False)
    reason = Column(Text, default="")
    granted_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    subject = Column(String(120), default="General")
    file_path = Column(String(500), nullable=False)
    mime_type = Column(String(120), nullable=False)
    status = Column(SAEnum(DocStatus), default=DocStatus.uploaded, nullable=False)
    question_count = Column(Integer, default=0, nullable=False)
    error_message = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    questions = relationship("Question", backref="document", cascade="all, delete-orphan", order_by="Question.position")


class Export(Base):
    __tablename__ = "exports"
    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Question(Base):
    __tablename__ = "questions"
    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    position = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)
    q_type = Column(String(40), default="short")
    marks = Column(Numeric(5, 1), nullable=True)
    readability = Column(SAEnum(Readability), default=Readability.clear, nullable=False)
    answer = relationship("Answer", backref="question", uselist=False, cascade="all, delete-orphan")


class Answer(Base):
    __tablename__ = "answers"
    id = Column(Integer, primary_key=True, index=True)
    question_id = Column(Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, unique=True)
    text = Column(Text, default="", nullable=False)
    source = Column(String(20), default="draft")  # draft | edited
    is_uncertain = Column(Boolean, default=False, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class UsageRecord(Base):
    __tablename__ = "usage_records"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    action = Column(String(60), nullable=False)
    detail = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    admin_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    action = Column(String(80), nullable=False, index=True)
    target_type = Column(String(60), default="")
    target_id = Column(String(60), default="")
    details = Column(Text, default="{}")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class AppConfig(Base):
    __tablename__ = "app_config"
    key = Column(String(80), primary_key=True)
    value = Column(Text, nullable=False)  # JSON-encoded
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class Announcement(Base):
    __tablename__ = "announcements"
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    body = Column(Text, default="")
    is_active = Column(Boolean, default=True, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    subject = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    status = Column(String(30), default="open")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Redemption(Base):
    __tablename__ = "redemptions"
    id = Column(Integer, primary_key=True, index=True)
    code_id = Column(Integer, ForeignKey("promo_codes.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    __table_args__ = (UniqueConstraint("code_id", "user_id", name="uq_code_user"),)
