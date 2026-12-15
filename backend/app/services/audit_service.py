"""Append-only audit trail helper.

Every security- or operations-relevant action calls ``record_audit``. Records
are never updated or deleted through the application.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.logging import get_logger, request_id_var
from app.core.rate_limit import client_ip
from app.db.models.audit import AuditEvent
from app.db.models.enums import ActorType
from app.db.models.identity import User

logger = get_logger(__name__)


def record_audit(
    db: Session,
    *,
    action: str,
    organization_id: uuid.UUID | None = None,
    entity_type: str = "",
    entity_id: str | uuid.UUID | None = None,
    description: str = "",
    actor: User | None = None,
    actor_type: str = ActorType.USER,
    actor_label: str | None = None,
    data: dict[str, Any] | None = None,
    request: Request | None = None,
) -> AuditEvent:
    if actor is not None:
        actor_type = ActorType.USER
        actor_user_id: uuid.UUID | None = actor.id
        actor_label = actor_label or actor.email
        organization_id = organization_id or actor.organization_id
    else:
        actor_user_id = None
        actor_label = actor_label or "system"

    ip_address = None
    user_agent = None
    if request is not None:
        user_agent = request.headers.get("user-agent")
        # Same resolution as the rate limiter, so the address recorded here and
        # the address an attempt was bucketed under can never disagree.
        ip_address = client_ip(request)

    event = AuditEvent(
        organization_id=organization_id,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        actor_label=actor_label[:160],
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        description=description,
        ip_address=ip_address,
        user_agent=(user_agent or "")[:255] or None,
        request_id=request_id_var.get() if request_id_var.get() != "-" else None,
        data=data or {},
    )
    db.add(event)
    logger.info(
        "audit",
        extra={"ctx": {"action": action, "entity": entity_type, "entity_id": str(entity_id or "")}},
    )
    return event
