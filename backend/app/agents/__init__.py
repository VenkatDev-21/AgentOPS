"""The seven agents plus the registry the orchestrator uses."""

from __future__ import annotations

from app.agents.action import ActionAgent
from app.agents.base import Agent, AgentContext, AgentOutcome, EvidenceDraft
from app.agents.intake import IntakeAgent
from app.agents.investigation import InvestigationAgent
from app.agents.remediation_planner import RemediationPlannerAgent
from app.agents.reporting import ReportingAgent
from app.agents.root_cause import RootCauseAgent
from app.agents.verification import VerificationAgent

AGENT_REGISTRY: dict[str, Agent] = {
    "intake": IntakeAgent(),
    "investigation": InvestigationAgent(),
    "root_cause": RootCauseAgent(),
    "remediation_planner": RemediationPlannerAgent(),
    "action": ActionAgent(),
    "verification": VerificationAgent(),
    "reporting": ReportingAgent(),
}

__all__ = [
    "AGENT_REGISTRY",
    "ActionAgent",
    "Agent",
    "AgentContext",
    "AgentOutcome",
    "EvidenceDraft",
    "IntakeAgent",
    "InvestigationAgent",
    "RemediationPlannerAgent",
    "ReportingAgent",
    "RootCauseAgent",
    "VerificationAgent",
]
