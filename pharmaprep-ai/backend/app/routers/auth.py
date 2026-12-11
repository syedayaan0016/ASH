"""Registration, login, session and password change."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Role, UsageRecord, User
from app.schemas import LoginIn, PasswordIn, RegisterIn, TokenOut, UserOut
from app.security import create_access_token, get_current_user, hash_password, verify_password
from app.services.audit import log_audit
from app.services.subscription import expire_stale, get_config

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenOut, status_code=201)
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    cfg = get_config(db)
    if not cfg.get("registration_open", True):
        raise HTTPException(status_code=403, detail="Registration is currently closed")
    email = payload.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    if payload.student_id and db.query(User).filter(User.student_id == payload.student_id).first():
        raise HTTPException(status_code=409, detail="This student ID is already registered")
    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        student_id=payload.student_id,
        password_hash=hash_password(payload.password),
        role=Role.student,
    )
    db.add(user)
    db.flush()
    db.add(UsageRecord(user_id=user.id, action="user.registered"))
    db.commit()
    return TokenOut(access_token=create_access_token(user.id), user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenOut)
def login(payload: LoginIn, db: Session = Depends(get_db)):
    expire_stale(db)
    user = db.query(User).filter(User.email == payload.email.lower().strip()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account is suspended")
    from datetime import datetime, timezone
    user.last_login_at = datetime.now(timezone.utc)
    if user.role != Role.student:
        log_audit(db, user.id, "admin.login", "user", user.id, {"method": "password"})
    db.commit()
    return TokenOut(access_token=create_access_token(user.id), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)


@router.post("/change-password", status_code=204)
def change_password(payload: PasswordIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    user.password_hash = hash_password(payload.new_password)
    log_audit(db, user.id, "user.password_changed", "user", user.id)
    db.commit()


@router.post("/logout", status_code=204)
def logout(user: User = Depends(get_current_user)):
    """Sessions are stateless JWTs; the client discards the token. Token theft needs secret rotation."""
    return None
