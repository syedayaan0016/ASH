"""Request/response schemas (validated at the API boundary)."""
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import DocStatus, PlanType, Readability, Role, SubscriptionStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=150)
    student_id: str | None = Field(default=None, max_length=60)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: "UserOut"


class UserOut(ORMModel):
    id: int
    email: EmailStr
    full_name: str
    student_id: str | None
    role: Role
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None


class UserAdminOut(UserOut):
    admin_notes: str = ""


class UserPatch(BaseModel):
    full_name: str | None = None
    student_id: str | None = None
    is_active: bool | None = None
    role: Role | None = None
    admin_notes: str | None = None


class ConfigOut(BaseModel):
    subscription_price_inr: int
    subscription_duration_days: int
    auto_renewal: bool
    app_name: str
    maintenance_mode: bool
    registration_open: bool
    max_upload_mb: int
    upload_limit_daily: int
    ai_provider: str
    support_email: str
    terms_url: str
    privacy_url: str
    announcement: str
    payment_enabled: bool


class ConfigPatch(BaseModel):
    subscription_price_inr: int | None = Field(default=None, ge=1, le=100000)
    subscription_duration_days: int | None = Field(default=None, ge=1, le=3650)
    auto_renewal: bool | None = None
    app_name: str | None = Field(default=None, min_length=1, max_length=100)
    maintenance_mode: bool | None = None
    registration_open: bool | None = None
    max_upload_mb: int | None = Field(default=None, ge=1, le=100)
    upload_limit_daily: int | None = Field(default=None, ge=1, le=1000)
    support_email: str | None = None
    terms_url: str | None = None
    privacy_url: str | None = None
    announcement: str | None = None


class SubscriptionOut(ORMModel):
    id: int
    plan_type: PlanType
    status: SubscriptionStatus
    starts_at: datetime
    expires_at: datetime | None
    source: str
    reason: str = ""


class AccessOut(BaseModel):
    has_access: bool
    subscription: SubscriptionOut | None
    price_inr: int
    duration_days: int
    auto_renewal: bool


class GrantIn(BaseModel):
    user_ids: list[int] = Field(min_length=1)
    duration_days: int | None = Field(default=None, ge=1, le=36500)
    lifetime: bool = False
    reason: str = Field(default="", max_length=500)


class PromoIn(BaseModel):
    code: str = Field(min_length=4, max_length=40)
    discount_percent: int = Field(default=100, ge=1, le=100)
    duration_days: int = Field(default=90, ge=1, le=3650)
    max_uses: int = Field(default=1, ge=1, le=100000)
    expires_at: datetime | None = None


class PromoOut(ORMModel):
    id: int
    code: str
    discount_percent: int
    duration_days: int
    max_uses: int
    uses: int
    expires_at: datetime | None
    is_active: bool
    created_at: datetime


class RedeemIn(BaseModel):
    code: str = Field(min_length=4, max_length=40)


class PaymentOut(ORMModel):
    id: int
    user_id: int
    provider: str
    provider_order_id: str
    amount: Decimal
    currency: str
    status: str
    failure_reason: str = ""
    created_at: datetime


class RefundIn(BaseModel):
    payment_id: int
    amount: Decimal | None = None
    reason: str = Field(default="", max_length=500)


class CheckoutOut(BaseModel):
    order_id: str
    amount: Decimal
    currency: str
    provider: str
    checkout_url: str | None
    note: str = ""


class QuestionOut(ORMModel):
    id: int
    position: int
    text: str
    q_type: str
    marks: Decimal | None
    readability: Readability
    answer: "AnswerOut | None" = None


class AnswerOut(ORMModel):
    id: int
    text: str
    source: str
    is_uncertain: bool
    updated_at: datetime


class DocumentOut(ORMModel):
    id: int
    title: str
    subject: str
    status: DocStatus
    question_count: int
    error_message: str = ""
    created_at: datetime


class DocumentDetailOut(DocumentOut):
    questions: list[QuestionOut] = []


class AnswerPatch(BaseModel):
    text: str = Field(max_length=20000)
    source: str = "edited"


class QuestionPatch(BaseModel):
    text: str | None = None
    marks: Decimal | None = None
    q_type: str | None = None


class ExtractOut(BaseModel):
    document: DocumentOut
    questions: list[QuestionOut]
    warnings: list[str] = []


class UsageOut(BaseModel):
    uploads: int
    generated: int
    exports: int
    recent: list[dict[str, Any]] = []


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = ""
    is_active: bool = True


class SupportIn(BaseModel):
    subject: str = Field(min_length=2, max_length=200)
    message: str = Field(min_length=5, max_length=5000)


class AuditOut(ORMModel):
    id: int
    admin_id: int | None
    action: str
    target_type: str
    target_id: str
    details: str
    created_at: datetime


class RoleChangeIn(BaseModel):
    user_id: int
    role: Role


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


TokenOut.model_rebuild()
QuestionOut.model_rebuild()
