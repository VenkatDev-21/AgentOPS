"""Dashboard and analytics endpoints (read-only, all roles)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession
from app.schemas.dashboard import (
    AgentPerformanceResponse,
    BreakdownResponse,
    DashboardSummary,
    LogOverview,
    TrendResponse,
)
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummary, summary="Executive dashboard metrics")
def get_summary(
    user: CurrentUser,
    db: DbSession,
    window_days: Annotated[int, Query(ge=1, le=365, description="Rolling window in days")] = 30,
) -> DashboardSummary:
    return AnalyticsService(db).summary(user.organization_id, window_days=window_days)


@router.get("/trend", response_model=TrendResponse, summary="Incidents opened vs resolved per day")
def get_trend(
    user: CurrentUser,
    db: DbSession,
    days: Annotated[int, Query(ge=7, le=90)] = 14,
) -> TrendResponse:
    return AnalyticsService(db).trend(user.organization_id, days=days)


@router.get("/breakdowns", response_model=BreakdownResponse, summary="Severity, status, service mix")
def get_breakdowns(
    user: CurrentUser,
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> BreakdownResponse:
    return AnalyticsService(db).breakdowns(user.organization_id, days=days)


@router.get(
    "/agents",
    response_model=AgentPerformanceResponse,
    summary="Agent throughput, latency and token usage",
)
def get_agent_performance(
    user: CurrentUser,
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> AgentPerformanceResponse:
    return AnalyticsService(db).agent_performance(user.organization_id, days=days)


@router.get("/logs", response_model=LogOverview, summary="Log volume and error hotspots")
def get_log_overview(
    user: CurrentUser,
    db: DbSession,
    hours: Annotated[int, Query(ge=1, le=720)] = 24,
) -> LogOverview:
    return AnalyticsService(db).log_overview(user.organization_id, hours=hours)
