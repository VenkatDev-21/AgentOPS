"""Shared org-scoped audit helper for the code intelligence domain.

The repository audit trail (``RepositoryAuditEvent``) must also capture events
that happen outside a request — the scan worker has no ``User``. This helper is
the one place that knows how to write those rows, so services and the worker
stay consistent (audit finding F7).
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.db.models.code import RepositoryAuditEvent
from app.db.models.identity import User


def record_repo_event(
    db: Session,
    *,
    organization_id: uuid.UUID,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID | None = None,
    description: str = "",
    repository_id: uuid.UUID | None = None,
    actor: User | None = None,
    actor_label: str = "system",
    data: dict | None = None,
) -> None:
    """Append one org-scoped audit event; safe to call from workers (no User)."""
    db.add(
        RepositoryAuditEvent(
            organization_id=organization_id,
            repository_id=repository_id,
            action=action[:80],
            entity_type=entity_type[:40],
            entity_id=str(entity_id)[:64] if entity_id is not None else None,
            description=description[:500],
            actor_id=actor.id if actor else None,
            actor_label=(actor.email if actor else actor_label)[:160],
            data=data or {},
        )
    )
