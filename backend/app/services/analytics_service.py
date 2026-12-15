"""Read-only aggregation queries behind the dashboard and analytics screens.

Design notes:

* All metrics are computed with SQL aggregates instead of loading rows into
  Python. The one exception is mean-time metrics, where subtracting two
  timestamps is not portable between SQLite and PostgreSQL, so a bounded set of
  recent timestamps is folded in Python.
* Every query is scoped by ``organization_id``; there is no global read path.
* Windows are always ``(now - N days, now]`` so the dashboard is deterministic.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db.models.agent import AgentRun, AgentStep
from app.db.models.enums import (
    ACTIVE_INCIDENT_STATUSES,
    SEVERITY_WEIGHT,
    AgentRunStatus,
    AlertStatus,
    ApprovalStatus,
    LogLevel,
    ServiceStatus,
    Severity,
)
from app.db.models.incident import Alert, Incident
from app.db.models.log import LogEvent
from app.db.models.remediation import Approval
from app.db.models.service import Service
from app.schemas.dashboard import (
    AgentPerformanceResponse,
    AgentPerformanceRow,
    BreakdownItem,
    BreakdownResponse,
    DashboardSummary,
    LogOverview,
    TrendPoint,
    TrendResponse,
)

_ERROR_LEVELS = (LogLevel.ERROR, LogLevel.CRITICAL)
_MAX_MT_TRACKED = 2_000


def _pct_change(current: int | float, previous: int | float) -> float | None:
    if not previous:
        return None if not current else 100.0
    return round(((current - previous) / previous) * 100, 1)


def _minutes(delta: timedelta) -> float:
    return round(delta.total_seconds() / 60, 1)


class AnalyticsService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _scalar(self, stmt) -> int:
        value = self.db.execute(stmt).scalar()
        return int(value or 0)

    def _incidents_created_between(
        self, org_id: uuid.UUID, start: datetime, end: datetime | None = None
    ) -> int:
        stmt = select(func.count()).select_from(Incident).where(
            Incident.organization_id == org_id, Incident.created_at >= start
        )
        if end is not None:
            stmt = stmt.where(Incident.created_at < end)
        return self._scalar(stmt)

    # ------------------------------------------------------------------ #
    # Summary
    # ------------------------------------------------------------------ #
    def summary(self, organization_id: uuid.UUID, *, window_days: int = 30) -> DashboardSummary:
        now = datetime.now(UTC)
        start = now - timedelta(days=window_days)
        previous_start = start - timedelta(days=window_days)

        active = self._scalar(
            select(func.count())
            .select_from(Incident)
            .where(
                Incident.organization_id == organization_id,
                Incident.status.in_([str(s) for s in ACTIVE_INCIDENT_STATUSES]),
            )
        )
        critical_active = self._scalar(
            select(func.count())
            .select_from(Incident)
            .where(
                Incident.organization_id == organization_id,
                Incident.status.in_([str(s) for s in ACTIVE_INCIDENT_STATUSES]),
                Incident.severity == Severity.CRITICAL,
            )
        )
        unassigned = self._scalar(
            select(func.count())
            .select_from(Incident)
            .where(
                Incident.organization_id == organization_id,
                Incident.status.in_([str(s) for s in ACTIVE_INCIDENT_STATUSES]),
                Incident.assigned_to_id.is_(None),
            )
        )

        created_now = self._incidents_created_between(organization_id, start)
        created_prev = self._incidents_created_between(organization_id, previous_start, start)
        resolved_now = self._scalar(
            select(func.count())
            .select_from(Incident)
            .where(
                Incident.organization_id == organization_id,
                Incident.resolved_at.is_not(None),
                Incident.resolved_at >= start,
            )
        )
        resolved_prev = self._scalar(
            select(func.count())
            .select_from(Incident)
            .where(
                Incident.organization_id == organization_id,
                Incident.resolved_at.is_not(None),
                Incident.resolved_at >= previous_start,
                Incident.resolved_at < start,
            )
        )

        open_alerts = self._scalar(
            select(func.count())
            .select_from(Alert)
            .where(Alert.organization_id == organization_id, Alert.status == AlertStatus.OPEN)
        )
        pending_approvals = self._scalar(
            select(func.count())
            .select_from(Approval)
            .where(
                Approval.organization_id == organization_id,
                Approval.status == ApprovalStatus.PENDING,
            )
        )

        service_total = self._scalar(
            select(func.count()).select_from(Service).where(Service.organization_id == organization_id)
        )
        service_health: dict[str, int] = {
            str(status): 0 for status in ServiceStatus
        }
        for status, count in self.db.execute(
            select(Service.status, func.count())
            .where(Service.organization_id == organization_id)
            .group_by(Service.status)
        ):
            service_health[str(status)] = int(count)
        services_impacted = service_health[str(ServiceStatus.DOWN)] + service_health[
            str(ServiceStatus.DEGRADED)
        ]

        mtta, mttr = self._mean_times(organization_id, start)

        log_events = self._scalar(
            select(func.count())
            .select_from(LogEvent)
            .where(LogEvent.organization_id == organization_id, LogEvent.timestamp >= start)
        )
        error_events = self._scalar(
            select(func.count())
            .select_from(LogEvent)
            .where(
                LogEvent.organization_id == organization_id,
                LogEvent.timestamp >= start,
                LogEvent.level.in_([str(level) for level in _ERROR_LEVELS]),
            )
        )

        runs = self._scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(AgentRun.organization_id == organization_id, AgentRun.created_at >= start)
        )
        completed_runs = self._scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(
                AgentRun.organization_id == organization_id,
                AgentRun.created_at >= start,
                AgentRun.status == AgentRunStatus.COMPLETED,
            )
        )
        failed_runs = self._scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(
                AgentRun.organization_id == organization_id,
                AgentRun.created_at >= start,
                AgentRun.status == AgentRunStatus.FAILED,
            )
        )
        finished = completed_runs + failed_runs
        success_rate = round(completed_runs / finished, 3) if finished else None

        tokens, cost = self.db.execute(
            select(
                func.coalesce(func.sum(AgentRun.total_prompt_tokens + AgentRun.total_completion_tokens), 0),
                func.coalesce(func.sum(AgentRun.estimated_cost_usd), 0.0),
            ).where(AgentRun.organization_id == organization_id, AgentRun.created_at >= start)
        ).one()

        return DashboardSummary(
            generated_at=now,
            window_days=window_days,
            active_incidents=active,
            critical_active_incidents=critical_active,
            unassigned_active_incidents=unassigned,
            incidents_created=created_now,
            incidents_resolved=resolved_now,
            open_alerts=open_alerts,
            pending_approvals=pending_approvals,
            services_total=service_total,
            services_impacted=services_impacted,
            mtta_minutes=mtta,
            mttr_minutes=mttr,
            log_events_window=log_events,
            error_events_window=error_events,
            agent_runs_window=runs,
            agent_success_rate=success_rate,
            tokens_used_window=int(tokens or 0),
            estimated_cost_window=round(float(cost or 0.0), 6),
            service_health=service_health,
            deltas={
                "incidents_created": _pct_change(created_now, created_prev),
                "incidents_resolved": _pct_change(resolved_now, resolved_prev),
            },
        )

    def _mean_times(
        self, organization_id: uuid.UUID, start: datetime
    ) -> tuple[float | None, float | None]:
        rows = self.db.execute(
            select(Incident.detected_at, Incident.acknowledged_at, Incident.resolved_at)
            .where(
                Incident.organization_id == organization_id,
                Incident.detected_at >= start,
                or_(Incident.resolved_at.is_not(None), Incident.acknowledged_at.is_not(None)),
            )
            .order_by(Incident.detected_at.desc())
            .limit(_MAX_MT_TRACKED)
        ).all()
        ack_deltas: list[float] = []
        resolve_deltas: list[float] = []
        for detected, acknowledged, resolved in rows:
            if detected is None:
                continue
            if acknowledged is not None:
                ack_deltas.append(_minutes(acknowledged - detected))
            if resolved is not None:
                resolve_deltas.append(_minutes(resolved - detected))
        mtta = round(sum(ack_deltas) / len(ack_deltas), 1) if ack_deltas else None
        mttr = round(sum(resolve_deltas) / len(resolve_deltas), 1) if resolve_deltas else None
        return mtta, mttr

    # ------------------------------------------------------------------ #
    # Trend
    # ------------------------------------------------------------------ #
    def trend(self, organization_id: uuid.UUID, *, days: int = 14) -> TrendResponse:
        now = datetime.now(UTC)
        start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)

        created_rows = self.db.execute(
            select(func.date(Incident.created_at), Incident.severity, func.count())
            .where(Incident.organization_id == organization_id, Incident.created_at >= start)
            .group_by(func.date(Incident.created_at), Incident.severity)
        ).all()
        resolved_rows = self.db.execute(
            select(func.date(Incident.resolved_at), func.count())
            .where(
                Incident.organization_id == organization_id,
                Incident.resolved_at.is_not(None),
                Incident.resolved_at >= start,
            )
            .group_by(func.date(Incident.resolved_at))
        ).all()

        buckets: dict[str, dict[str, float]] = {}
        for day, severity, count in created_rows:
            key = str(day)
            bucket = buckets.setdefault(key, {"created": 0, "resolved": 0, "weight": 0.0})
            bucket["created"] += count
            bucket["weight"] += SEVERITY_WEIGHT.get(str(severity), 3) * count
        for day, count in resolved_rows:
            key = str(day)
            buckets.setdefault(key, {"created": 0, "resolved": 0, "weight": 0.0})
            buckets[key]["resolved"] += count

        points: list[TrendPoint] = []
        for offset in range(days):
            day = (start + timedelta(days=offset)).date()
            bucket = buckets.get(day.isoformat(), {"created": 0, "resolved": 0, "weight": 0.0})
            points.append(
                TrendPoint(
                    date=day,
                    created=int(bucket["created"]),
                    resolved=int(bucket["resolved"]),
                    severity_weight=round(bucket["weight"], 2),
                )
            )
        return TrendResponse(days=days, points=points)

    # ------------------------------------------------------------------ #
    # Breakdowns
    # ------------------------------------------------------------------ #
    def breakdowns(self, organization_id: uuid.UUID, *, days: int = 30) -> BreakdownResponse:
        start = datetime.now(UTC) - timedelta(days=days)

        severity_rows = dict(
            self.db.execute(
                select(Incident.severity, func.count())
                .where(Incident.organization_id == organization_id, Incident.created_at >= start)
                .group_by(Incident.severity)
            ).all()
        )
        status_rows = dict(
            self.db.execute(
                select(Incident.status, func.count())
                .where(
                    Incident.organization_id == organization_id,
                    Incident.status.in_([str(s) for s in ACTIVE_INCIDENT_STATUSES]),
                )
                .group_by(Incident.status)
            ).all()
        )
        service_rows = self.db.execute(
            select(Service.name, func.count(Incident.id))
            .join(Incident, Incident.service_id == Service.id)
            .where(Incident.organization_id == organization_id, Incident.created_at >= start)
            .group_by(Service.name)
            .order_by(func.count(Incident.id).desc())
            .limit(8)
        ).all()
        level_rows = dict(
            self.db.execute(
                select(LogEvent.level, func.count())
                .where(LogEvent.organization_id == organization_id, LogEvent.timestamp >= start)
                .group_by(LogEvent.level)
            ).all()
        )

        severity = [
            BreakdownItem(key=str(item), label=str(item).title(), count=int(severity_rows.get(item, 0)))
            for item in Severity
        ]
        status = [
            BreakdownItem(
                key=str(item),
                label=str(item).replace("_", " ").title(),
                count=int(status_rows.get(item, 0)),
            )
            for item in ACTIVE_INCIDENT_STATUSES
        ]
        return BreakdownResponse(
            severity=severity,
            status=status,
            services=[BreakdownItem(key=name, label=name, count=int(count)) for name, count in service_rows],
            log_levels=[
                BreakdownItem(key=str(level), label=str(level), count=int(level_rows.get(level, 0)))
                for level in LogLevel
            ],
        )

    # ------------------------------------------------------------------ #
    # Agent performance
    # ------------------------------------------------------------------ #
    def agent_performance(
        self, organization_id: uuid.UUID, *, days: int = 30
    ) -> AgentPerformanceResponse:
        start = datetime.now(UTC) - timedelta(days=days)
        run_totals = self.db.execute(
            select(
                func.count(AgentRun.id),
                func.coalesce(func.sum(AgentRun.duration_ms), 0),
                func.coalesce(func.sum(AgentRun.total_prompt_tokens + AgentRun.total_completion_tokens), 0),
                func.coalesce(func.sum(AgentRun.estimated_cost_usd), 0.0),
            ).where(AgentRun.organization_id == organization_id, AgentRun.created_at >= start)
        ).one()
        runs, duration_sum, tokens, cost = run_totals
        completed = self._scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(
                AgentRun.organization_id == organization_id,
                AgentRun.created_at >= start,
                AgentRun.status == AgentRunStatus.COMPLETED,
            )
        )
        failed = self._scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(
                AgentRun.organization_id == organization_id,
                AgentRun.created_at >= start,
                AgentRun.status == AgentRunStatus.FAILED,
            )
        )
        avg_seconds = round((duration_sum or 0) / 1000 / runs, 2) if runs else None

        rows: list[AgentPerformanceRow] = []
        step_rows = self.db.execute(
            select(
                AgentStep.agent_name,
                func.count(AgentStep.id),
                func.avg(AgentStep.duration_ms),
                func.coalesce(func.sum(AgentStep.tokens_used), 0),
                func.coalesce(
                    func.sum(case((AgentStep.status == "failed", 1), else_=0)), 0
                ),
                func.max(AgentStep.completed_at),
            )
            .join(AgentRun, AgentRun.id == AgentStep.agent_run_id)
            .where(AgentRun.organization_id == organization_id, AgentRun.created_at >= start)
            .group_by(AgentStep.agent_name)
            .order_by(func.count(AgentStep.id).desc())
        ).all()
        for name, steps, avg_duration, step_tokens, failed_steps, last_run in step_rows:
            rows.append(
                AgentPerformanceRow(
                    agent_name=str(name),
                    steps=int(steps),
                    avg_duration_ms=round(float(avg_duration), 1) if avg_duration else None,
                    total_tokens=int(step_tokens or 0),
                    failed_steps=int(failed_steps or 0),
                    last_run_at=last_run,
                )
            )

        return AgentPerformanceResponse(
            window_days=days,
            runs=int(runs or 0),
            completed_runs=completed,
            failed_runs=failed,
            avg_run_seconds=avg_seconds,
            total_tokens=int(tokens or 0),
            estimated_cost_usd=round(float(cost or 0.0), 6),
            rows=rows,
        )

    # ------------------------------------------------------------------ #
    # Logs
    # ------------------------------------------------------------------ #
    def log_overview(self, organization_id: uuid.UUID, *, hours: int = 24) -> LogOverview:
        start = datetime.now(UTC) - timedelta(hours=hours)
        total = self._scalar(
            select(func.count())
            .select_from(LogEvent)
            .where(LogEvent.organization_id == organization_id, LogEvent.timestamp >= start)
        )
        error_total = self._scalar(
            select(func.count())
            .select_from(LogEvent)
            .where(
                LogEvent.organization_id == organization_id,
                LogEvent.timestamp >= start,
                LogEvent.level.in_([str(level) for level in _ERROR_LEVELS]),
            )
        )
        distinct_services = self._scalar(
            select(func.count(func.distinct(LogEvent.service_name))).where(
                LogEvent.organization_id == organization_id,
                LogEvent.timestamp >= start,
                LogEvent.service_name.is_not(None),
            )
        )
        level_rows = dict(
            self.db.execute(
                select(LogEvent.level, func.count())
                .where(LogEvent.organization_id == organization_id, LogEvent.timestamp >= start)
                .group_by(LogEvent.level)
            ).all()
        )
        top_rows = self.db.execute(
            select(LogEvent.service_name, func.count())
            .where(
                LogEvent.organization_id == organization_id,
                LogEvent.timestamp >= start,
                LogEvent.level.in_([str(level) for level in _ERROR_LEVELS]),
                LogEvent.service_name.is_not(None),
            )
            .group_by(LogEvent.service_name)
            .order_by(func.count().desc())
            .limit(8)
        ).all()
        return LogOverview(
            window_hours=hours,
            total_events=total,
            error_events=error_total,
            distinct_services=distinct_services,
            by_level=[
                BreakdownItem(key=str(level), label=str(level), count=int(level_rows.get(level, 0)))
                for level in LogLevel
            ],
            top_error_services=[
                BreakdownItem(key=str(name), label=str(name), count=int(count))
                for name, count in top_rows
            ],
        )


__all__ = ["AnalyticsService"]
