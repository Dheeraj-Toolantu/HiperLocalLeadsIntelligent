from __future__ import annotations

from sqlalchemy.orm import Session

from .models import AuditEvent, User


def audit(
    db: Session,
    user: User | None,
    category: str,
    action: str,
    entity: str | None = None,
    entity_id: object | None = None,
    details: dict | None = None,
    tenant_id: int | None = None,
) -> None:
    """Record an audit event. Details must not contain unnecessary personal data."""
    db.add(
        AuditEvent(
            tenant_id=tenant_id if tenant_id is not None else (user.tenant_id if user else None),
            user_id=user.id if user else None,
            user_email=user.email if user else None,
            category=category,
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id is not None else None,
            details=details or {},
        )
    )
