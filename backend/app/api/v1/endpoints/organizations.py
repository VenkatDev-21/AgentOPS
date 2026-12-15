"""Organization provisioning and invitation management (audit finding F3)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, status

from app.api.deps import AdminUser, CurrentUser, DbSession
from app.schemas.auth import (
    InviteCreate,
    InviteCreatedResponse,
    InviteSummary,
    OrganizationProvisionRequest,
    ProvisionedOrganizationResponse,
)
from app.services import invite_service
from app.services.audit_service import record_audit
from app.services.organization_service import provision_organization

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.post(
    "",
    response_model=ProvisionedOrganizationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Provision a new organization (if enabled)",
)
def provision(
    payload: OrganizationProvisionRequest, request: Request, user: CurrentUser, db: DbSession
) -> ProvisionedOrganizationResponse:
    """Creates a new organization plus an administrator account for the
    caller in it. The password is required because accounts are per
    organization; it is never logged or echoed back."""
    organization, _admin = provision_organization(
        db, actor=user, name=payload.name, password=payload.password, request=request
    )
    return ProvisionedOrganizationResponse(
        organization={
            "id": organization.id,
            "name": organization.name,
            "slug": organization.slug,
        },
        admin_email=user.email,
        note=(
            "Sign in with email + this password and 'organization': "
            f"\"{organization.slug}\" to enter the new organization."
        ),
    )


@router.post(
    "/invites",
    response_model=InviteCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Invite a teammate (administrators only)",
)
def create_invite(
    payload: InviteCreate, request: Request, user: AdminUser, db: DbSession
) -> InviteCreatedResponse:
    invite, token = invite_service.create_invite(
        db,
        organization_id=user.organization_id,
        email=payload.email,
        role=payload.role,
        created_by=user,
    )
    record_audit(
        db,
        action="org.invite_created",
        entity_type="organization",
        entity_id=user.organization_id,
        description=f"Invitation created for {payload.email} as {payload.role}",
        actor=user,
        request=request,
        data={"email": payload.email, "role": payload.role},
    )
    db.commit()
    return InviteCreatedResponse(
        id=invite.id,
        email=invite.email,
        role=invite.role,
        token=token,
        expires_at=invite.expires_at,
    )


@router.get(
    "/invites",
    response_model=list[InviteSummary],
    summary="Pending invitations (administrators only)",
)
def list_invites(user: AdminUser, db: DbSession) -> list[InviteSummary]:
    return [
        InviteSummary(
            id=invite.id,
            email=invite.email,
            role=invite.role,
            expires_at=invite.expires_at,
            created_at=invite.created_at,
        )
        for invite in invite_service.list_pending_invites(db, user.organization_id)
    ]


@router.delete(
    "/invites/{invite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a pending invitation (administrators only)",
)
def revoke_invite(
    invite_id: uuid.UUID, request: Request, user: AdminUser, db: DbSession
) -> None:
    invite_service.revoke_invite(db, user.organization_id, invite_id)
    record_audit(
        db,
        action="org.invite_revoked",
        entity_type="organization",
        entity_id=user.organization_id,
        description=f"Invitation {invite_id} revoked",
        actor=user,
        request=request,
    )
    db.commit()
