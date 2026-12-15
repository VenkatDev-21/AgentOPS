"""Service registry endpoints: CRUD, dependencies, graph, health, impact."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, status

from app.api.deps import AdminUser, CurrentUser, DbSession, OperatorUser
from app.schemas.common import MessageResponse, Page
from app.schemas.service import (
    DependencyCreate,
    DependencyResponse,
    HealthCheckResult,
    ImpactAnalysis,
    ServiceCreate,
    ServiceGraphResponse,
    ServiceResponse,
    ServiceUpdate,
)
from app.services.service_service import ServiceService

router = APIRouter(prefix="/services", tags=["services"])


@router.get("", response_model=Page[ServiceResponse], summary="List services")
def list_services(
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=120)] = None,
    service_status: Annotated[
        str | None, Query(alias="status", pattern="^(operational|degraded|down|unknown)$")
    ] = None,
    environment: Annotated[
        str | None, Query(pattern="^(production|staging|development|simulation)$")
    ] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[ServiceResponse]:
    return ServiceService(db).list_services(
        user,
        query=q,
        status=service_status,
        environment=environment,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a service",
)
def create_service(
    payload: ServiceCreate, request: Request, user: OperatorUser, db: DbSession
) -> ServiceResponse:
    return ServiceService(db).create_service(user, payload, request)


# Static paths must be declared before "/{service_id}" so they are not captured
# by the UUID path parameter.
@router.get(
    "/dependencies",
    response_model=list[DependencyResponse],
    summary="List every dependency edge",
)
def list_dependencies(user: CurrentUser, db: DbSession) -> list[DependencyResponse]:
    return ServiceService(db).list_dependencies(user)


@router.post(
    "/dependencies",
    response_model=DependencyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a dependency (cycle-safe)",
)
def create_dependency(
    payload: DependencyCreate, request: Request, user: OperatorUser, db: DbSession
) -> DependencyResponse:
    return ServiceService(db).create_dependency(user, payload, request)


@router.delete(
    "/dependencies/{dependency_id}",
    response_model=MessageResponse,
    summary="Remove a dependency",
)
def delete_dependency(
    dependency_id: uuid.UUID,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> MessageResponse:
    ServiceService(db).delete_dependency(user, dependency_id, request)
    return MessageResponse(message="Dependency removed.")


@router.get(
    "/graph",
    response_model=ServiceGraphResponse,
    summary="Service graph for the topology map",
)
def service_graph(user: CurrentUser, db: DbSession) -> ServiceGraphResponse:
    return ServiceService(db).get_graph(user)


@router.get("/{service_id}", response_model=ServiceResponse, summary="Service detail")
def get_service(service_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ServiceResponse:
    return ServiceService(db).get_service(user, service_id)


@router.patch("/{service_id}", response_model=ServiceResponse, summary="Update a service")
def update_service(
    service_id: uuid.UUID,
    payload: ServiceUpdate,
    request: Request,
    user: OperatorUser,
    db: DbSession,
) -> ServiceResponse:
    return ServiceService(db).update_service(user, service_id, payload, request)


@router.delete(
    "/{service_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a service (admin only)",
)
def delete_service(
    service_id: uuid.UUID,
    request: Request,
    user: AdminUser,
    db: DbSession,
) -> Response:
    ServiceService(db).delete_service(user, service_id, request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{service_id}/health-check",
    response_model=HealthCheckResult,
    summary="Run a health check",
)
def check_health(
    service_id: uuid.UUID, request: Request, user: OperatorUser, db: DbSession
) -> HealthCheckResult:
    return ServiceService(db).check_health(user, service_id, request)


@router.get(
    "/{service_id}/impact",
    response_model=ImpactAnalysis,
    summary="Blast radius for a failing service",
)
def impact_analysis(
    service_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> ImpactAnalysis:
    return ServiceService(db).impact_analysis(user, service_id)
