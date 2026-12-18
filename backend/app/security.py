"""Authentication, role-based access control, tenant isolation and field encryption."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User

ROLES = ["platform_admin", "account_admin", "researcher", "marketing", "compliance"]

# Section 4 - roles and permissions
PERMISSIONS: dict[str, set[str]] = {
    "platform_admin": {"platform.manage", "sources.manage", "sources.view", "audit.view.all", "dashboard.view"},
    "account_admin": {
        "workspace.manage", "users.manage", "profile.edit", "keywords.edit", "searches.edit", "searches.run",
        "leads.view", "leads.review", "leads.assign", "leads.export", "dashboard.view", "sources.view",
        "suppression.view", "audit.view", "tuning.manage", "compliance.view",
    },
    "researcher": {
        "keywords.edit", "searches.edit", "searches.run", "leads.view", "leads.review", "leads.assign",
        "dashboard.view", "sources.view",
    },
    "marketing": {"leads.view", "leads.export", "dashboard.view", "leads.handoff"},
    "compliance": {
        "compliance.manage", "compliance.view", "suppression.view", "suppression.edit", "audit.view",
        "sources.view", "sources.review", "leads.view",
    },
}

bearer = HTTPBearer(auto_error=False)


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "tid": user.tenant_id,
        "role": user.role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_ttl_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User inactive")
    return user


def has_perm(user: User, perm: str) -> bool:
    return perm in PERMISSIONS.get(user.role, set())


def require(*perms: str):
    """Dependency: user must hold at least one of the given permissions."""

    def dep(user: User = Depends(get_current_user)) -> User:
        if not any(has_perm(user, p) for p in perms):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Role '{user.role}' lacks permission")
        return user

    return dep


def tenant_user(*perms: str):
    """Dependency for tenant-scoped endpoints: user must belong to a workspace."""

    inner = require(*perms) if perms else get_current_user

    def dep(user: User = Depends(inner)) -> User:
        if user.tenant_id is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This endpoint requires a business workspace user")
        return user

    return dep


# --- field level encryption for volunteered contact data and DSR identifiers ---
_fernet = Fernet(settings.fernet_key())


def encrypt(value: str | None) -> str | None:
    if value is None:
        return None
    return _fernet.encrypt(value.encode()).decode()


def decrypt(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet.decrypt(value.encode()).decode()
    except InvalidToken:
        return None


def normalise_identifier(kind: str, value: str) -> str:
    v = value.strip().lower()
    if kind == "phone":
        v = "".join(ch for ch in v if ch.isdigit())[-10:]
    if kind == "author_ref":
        v = v.lstrip("@")
    if kind == "source_url":
        v = v.rstrip("/")
    return v


def identifier_hash(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}:{normalise_identifier(kind, value)}".encode()).hexdigest()


def mask(kind: str, value: str) -> str:
    v = value.strip()
    if kind == "email" and "@" in v:
        name, dom = v.split("@", 1)
        return (name[:2] + "***@" + dom) if name else "***@" + dom
    if kind == "phone":
        d = "".join(ch for ch in v if ch.isdigit())
        return "******" + d[-4:]
    if len(v) > 24:
        return v[:20] + "…"
    return v
