"""Dashboard and analytics response models."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class DashboardSummary(BaseModel):
    """Headline metrics for the executive dashboard.

    Every number is derived from the database at request time — nothing here is
    a hardcoded demo value. ``deltas`` compares the selected window with the
    immediately preceding window of the same length.
    """

    generated_at: datetime
    window_days: int
    active_incidents: int
    critical_active_incidents: int
    unassigned_active_incidents: int
    incidents_created: int
    incidents_resolved: int
    open_alerts: int
    pending_approvals: int
    services_total: int
    services_impacted: int
    mtta_minutes: float | None = Field(
        default=None, description="Mean time to acknowledge, minutes"
    )
    mttr_minutes: float | None = Field(default=None, description="Mean time to resolve, minutes")
    log_events_window: int
    error_events_window: int
    agent_runs_window: int
    agent_success_rate: float | None = None
    tokens_used_window: int
    estimated_cost_window: float
    service_health: dict[str, int]
    deltas: dict[str, float | None]


class TrendPoint(BaseModel):
    date: date
    created: int
    resolved: int
    severity_weight: float = Field(
        default=0.0, description="Sum of severity weights opened that day (higher = worse)"
    )


class TrendResponse(BaseModel):
    days: int
    points: list[TrendPoint]


class BreakdownItem(BaseModel):
    key: str
    label: str
    count: int


class BreakdownResponse(BaseModel):
    severity: list[BreakdownItem]
    status: list[BreakdownItem]
    services: list[BreakdownItem]
    log_levels: list[BreakdownItem]


class AgentPerformanceRow(BaseModel):
    agent_name: str
    steps: int
    avg_duration_ms: float | None
    total_tokens: int
    failed_steps: int
    last_run_at: datetime | None


class AgentPerformanceResponse(BaseModel):
    window_days: int
    runs: int
    completed_runs: int
    failed_runs: int
    avg_run_seconds: float | None
    total_tokens: int
    estimated_cost_usd: float
    rows: list[AgentPerformanceRow]


class LogOverview(BaseModel):
    window_hours: int
    total_events: int
    error_events: int
    distinct_services: int
    by_level: list[BreakdownItem]
    top_error_services: list[BreakdownItem]
