"""FR-001: registration, email verification, login, password reset, tenant-isolated workspaces."""
from __future__ import annotations

import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import settings
from ..db import get_db
from ..models import BusinessProfile, Tenant, User, utcnow
from ..security import (
    PERMISSIONS, create_access_token, get_current_user, hash_password, new_token, verify_password,
)
from ..serializers import user_dict

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterIn(BaseModel):
    company_name: str = Field(min_length=2, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    industry: str = "interior_design"


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


def _slugify(name: str, db: Session) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "workspace"
    slug, i = base, 1
    while db.scalar(select(Tenant.id).where(Tenant.slug == slug)):
        i += 1
        slug = f"{base}-{i}"
    return slug


def _password_ok(pw: str) -> bool:
    return bool(re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw))


@router.post("/register")
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if not _password_ok(body.password):
        raise HTTPException(400, "Password must contain letters and digits")
    if db.scalar(select(User.id).where(User.email == body.email.lower())):
        raise HTTPException(409, "An account with this email already exists")
    tenant = Tenant(name=body.company_name, slug=_slugify(body.company_name, db), plan="pilot")
    db.add(tenant)
    db.flush()
    db.add(BusinessProfile(tenant_id=tenant.id, company_name=body.company_name, industry=body.industry,
                           offerings=[], service_areas=[]))
    token = new_token()
    user = User(tenant_id=tenant.id, email=body.email.lower(), name=body.name, password_hash=hash_password(body.password),
                role="account_admin", verify_token=token)
    db.add(user)
    db.flush()
    audit(db, user, "auth", "account.registered", "tenant", tenant.id, {"plan": "pilot"})
    db.commit()
    out = {"message": "Account created. Please verify your email address to sign in."}
    if settings.dev_mode:
        out["dev_verification_token"] = token  # no mail server in dev
    return out


@router.post("/verify-email/{token}")
def verify_email(token: str, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.verify_token == token))
    if not user:
        raise HTTPException(400, "Invalid or already used verification link")
    user.email_verified = True
    user.verify_token = None
    audit(db, user, "auth", "email.verified", "user", user.id)
    db.commit()
    return {"message": "Email verified. You can now sign in."}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    if not user.active:
        raise HTTPException(403, "Account deactivated")
    if not user.email_verified:
        raise HTTPException(403, "Please verify your email before signing in")
    if user.tenant_id:
        t = db.get(Tenant, user.tenant_id)
        if t and t.status != "active":
            raise HTTPException(403, "Workspace suspended - contact support")
    user.last_login_at = utcnow()
    audit(db, user, "auth", "login", "user", user.id)
    db.commit()
    return {"access_token": create_access_token(user), "token_type": "bearer", "user": user_dict(user)}


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id else None
    return {
        "user": user_dict(user),
        "permissions": sorted(PERMISSIONS.get(user.role, set())),
        "tenant": {"id": tenant.id, "name": tenant.name, "slug": tenant.slug, "plan": tenant.plan} if tenant else None,
    }


@router.post("/forgot-password")
def forgot(body: ForgotIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    out = {"message": "If the account exists, a reset link has been sent."}
    if user:
        user.reset_token = new_token()
        user.reset_expires = utcnow() + timedelta(hours=2)
        audit(db, user, "auth", "password.reset_requested", "user", user.id)
        db.commit()
        if settings.dev_mode:
            out["dev_reset_token"] = user.reset_token
    return out


@router.post("/reset-password")
def reset(body: ResetIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.reset_token == body.token))
    if not user or not user.reset_expires or user.reset_expires < utcnow():
        raise HTTPException(400, "Invalid or expired reset link")
    if not _password_ok(body.password):
        raise HTTPException(400, "Password must contain letters and digits")
    user.password_hash = hash_password(body.password)
    user.reset_token = None
    user.reset_expires = None
    user.email_verified = True  # invite / reset links prove mailbox ownership
    audit(db, user, "auth", "password.reset", "user", user.id)
    db.commit()
    return {"message": "Password updated. You can now sign in."}
