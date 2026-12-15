"""Investigation runs: start, inspect, resume after approval, cancel.

Execution is synchronous on purpose in this build: a run performs at most seven
bounded steps and returns a complete result, which keeps the API simple and the
demo honest. A production deployment would enqueue this and stream progress.
"""

from __future__ import annotations

import uuid

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import AGENT_REGISTRY
from app.agents.orchestrator import Orchestrator
from app.core.errors import ConflictError, NotFoundError
from app.core.timeutils import utcnow
from app.db.models.agent import AgentRun
from app.db.models.enums import AgentRunStatus, IncidentStatus
from app.db.models.identity import User
from app.db.models.remediation import RemediationPlan
from app.db.models.report import IncidentReport
from app.llm.factory import provider_status
from app.repositories.agents import AgentRunRepository
from app.repositories.incidents import IncidentRepository
from app.schemas.agent import (
    AgentCatalogResponse,
    AgentInfo,
    AgentRunListItem,
    AgentRunResponse,
    StartInvestigationRequest,
)
from app.schemas.common import Page
from app.services.audit_service import record_audit
from app.services.incident_service import IncidentService

_AGENT_ORDER = (
    "intake",
    "investigation",
    "root_cause",
    "remediation_planner",
    "action",
    "verification",
    "reporting",
)
_AGENT_DESCRIPTIONS = {
    "intake": "Normalises the report, assesses severity and finds the first anomaly.",
    "investigation": "Correlates logs, alerts, dependencies and runbooks into hypotheses.",
    "root_cause": "Ranks hypotheses and commits to one evidence-backed explanation.",
    "remediation_planner": "Drafts an allow-listed plan that requires human approval.",
    "action": "Executes approved actions in the simulated environment only.",
    "verification": "Checks whether recovery criteria were met (simulated telemetry).",
    "reporting": "Assembles the reproducible post-incident report.",
}


class InvestigationService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.runs = AgentRunRepository(db)
        self.incidents = IncidentRepository(db)
        self.incident_service = IncidentService(db)

    # ------------------------------------------------------------------ reads
    def catalog(self) -> AgentCatalogResponse:
        agents = [
            AgentInfo(
                name=name,
                title=AGENT_REGISTRY[name].title,
                order=index,
                description=_AGENT_DESCRIPTIONS.get(name, ""),
            )
            for index, name in enumerate(_AGENT_ORDER, start=1)
        ]
        return AgentCatalogResponse(agents=agents, provider=provider_status())

    def list_runs(
        self,
        actor: User,
        *,
        incident_id: uuid.UUID | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> Page[AgentRunListItem]:
        result = self.runs.search(
            organization_id=actor.organization_id,
            incident_id=incident_id,
            status=status,
            page=page,
            page_size=page_size,
        )
        items = [AgentRunListItem.of(run) for run in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_run(self, actor: User, run_id: uuid.UUID) -> AgentRunResponse:
        return self._response(self._get_or_404(actor, run_id))

    # ----------------------------------------------------------------- writes
    def start(
        self,
        actor: User,
        payload: StartInvestigationRequest,
        request: Request | None = None,
    ) -> AgentRunResponse:
        incident = self.incidents.get_for_org(actor.organization_id, payload.incident_id)
        if incident is None:
            raise NotFoundError("Incident not found.")
        if incident.status in {IncidentStatus.RESOLVED, IncidentStatus.CLOSED}:
            raise ConflictError(
                "This incident is already resolved. Reopen it before starting an investigation."
            )
        active = self.runs.active_for_incident(incident.id)
        if active is not None:
            raise ConflictError(
                "An investigation is already active for this incident.",
                details={"run_id": str(active.id), "status": active.status},
            )

        run = AgentRun(
            organization_id=actor.organization_id,
            incident_id=incident.id,
            status=AgentRunStatus.RUNNING,
            workflow_version="1.0",
            initiated_by_id=actor.id,
            started_at=utcnow(),
            scope={
                "focus": payload.focus,
                "auto_resolve": payload.auto_resolve,
                "include_runbooks": payload.include_runbooks,
            },
            checkpoint={},
        )
        self.db.add(run)
        self.db.flush()

        if str(incident.status) != str(IncidentStatus.INVESTIGATING):
            self.incident_service.advance_from_agent(
                actor,
                incident.id,
                IncidentStatus.INVESTIGATING,
                note="AI investigation started",
            )

        record_audit(
            self.db,
            action="agent_run.started",
            entity_type="agent_run",
            entity_id=run.id,
            description=f"Investigation started for {incident.reference}",
            actor=actor,
            request=request,
            data={"incident_id": str(incident.id), "focus": payload.focus},
        )
        # Commit before execution so the run exists even if the process dies.
        self.db.commit()

        try:
            Orchestrator(
                self.db, incident=incident, run=self._get_or_404(actor, run.id), actor=actor
            ).execute()
        except Exception:
            self.db.commit()
            raise
        self.db.commit()
        return self._response(self._get_or_404(actor, run.id))

    def resume(
        self, actor: User, run_id: uuid.UUID, request: Request | None = None
    ) -> AgentRunResponse:
        run = self._get_or_404(actor, run_id)
        if run.status != AgentRunStatus.WAITING_APPROVAL:
            raise ConflictError("Only runs waiting for approval can be resumed.")

        incident = self.incidents.get_for_org(actor.organization_id, run.incident_id)
        if incident is None:
            raise NotFoundError("Incident not found.")

        run.resume_count += 1
        run.status = AgentRunStatus.RUNNING
        record_audit(
            self.db,
            action="agent_run.resumed",
            entity_type="agent_run",
            entity_id=run.id,
            description=f"Investigation resumed for {incident.reference}",
            actor=actor,
            request=request,
        )
        self.db.commit()

        try:
            Orchestrator(
                self.db, incident=incident, run=self._get_or_404(actor, run.id), actor=actor
            ).execute()
        except Exception:
            self.db.commit()
            raise
        self.db.commit()
        return self._response(self._get_or_404(actor, run.id))

    def cancel(
        self, actor: User, run_id: uuid.UUID, request: Request | None = None
    ) -> AgentRunResponse:
        run = self._get_or_404(actor, run_id)
        if run.status not in {
            AgentRunStatus.PENDING,
            AgentRunStatus.RUNNING,
            AgentRunStatus.WAITING_APPROVAL,
        }:
            raise ConflictError("Only pending, running or waiting runs can be cancelled.")

        run.cancel_requested = True
        run.status = AgentRunStatus.CANCELLED
        run.completed_at = utcnow()
        incident = self.incidents.get_for_org(actor.organization_id, run.incident_id)
        if incident is not None and str(incident.status) == str(IncidentStatus.AWAITING_APPROVAL):
            self.incident_service.advance_from_agent(
                actor,
                incident.id,
                IncidentStatus.INVESTIGATING,
                note="Investigation cancelled by operator",
            )
        record_audit(
            self.db,
            action="agent_run.cancelled",
            entity_type="agent_run",
            entity_id=run.id,
            description="Investigation cancelled",
            actor=actor,
            request=request,
        )
        self.db.commit()
        return self._response(self._get_or_404(actor, run.id))

    # ---------------------------------------------------------------- helpers
    def _get_or_404(self, actor: User, run_id: uuid.UUID) -> AgentRun:
        run = self.runs.get_for_org(actor.organization_id, run_id)
        if run is None:
            raise NotFoundError("Investigation run not found.")
        return run

    def _response(self, run: AgentRun) -> AgentRunResponse:
        plan_id = self.db.execute(
            select(RemediationPlan.id)
            .where(RemediationPlan.agent_run_id == run.id)
            .order_by(RemediationPlan.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        report_id = self.db.execute(
            select(IncidentReport.id)
            .where(IncidentReport.agent_run_id == run.id)
            .order_by(IncidentReport.version.desc())
            .limit(1)
        ).scalar_one_or_none()
        return AgentRunResponse.of(run, plan_id=plan_id, report_id=report_id)
