"""Agent contract and shared execution context.

Each agent receives a context bound to one incident and one run, returns a
structured outcome plus evidence drafts. Persistence (steps, evidence, plans)
is handled by the orchestrator so agents stay focused on reasoning and every
write happens in one auditable place.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.agents.tools import Toolbox
from app.db.models.agent import AgentRun
from app.db.models.identity import User
from app.db.models.incident import Incident
from app.llm.base import LLMConfigurationError, LLMError
from app.llm.client import LLMClient, build_user_prompt


@dataclass(slots=True)
class EvidenceDraft:
    """A traceable fact an agent relied on."""

    kind: str
    title: str
    description: str = ""
    source_type: str = "system"
    source_id: uuid.UUID | None = None
    source_ref: dict[str, Any] = field(default_factory=dict)
    observed_at: datetime | None = None
    relevance: float = 0.5


@dataclass(slots=True)
class AgentOutcome:
    summary: str
    output: dict[str, Any]
    evidence: list[EvidenceDraft] = field(default_factory=list)


@dataclass
class AgentContext:
    db: Session
    incident: Incident
    run: AgentRun
    actor: User | None
    tools: Toolbox
    llm: LLMClient
    state: dict[str, Any] = field(default_factory=dict)
    # Set once the approval gate has materialised the plan for this run.
    plan_id: str | None = None

    @property
    def organization_id(self) -> uuid.UUID:
        return self.incident.organization_id

    def finding(self, agent: str) -> dict[str, Any]:
        value = self.state.get(agent)
        return value if isinstance(value, dict) else {}


class Agent:
    name: str = "agent"
    title: str = "Agent"

    def run(self, ctx: AgentContext) -> AgentOutcome:  # pragma: no cover - abstract
        raise NotImplementedError

    # ------------------------------------------------------------------ utils
    def ask(
        self,
        ctx: AgentContext,
        *,
        instruction: str,
        sections: list[tuple[str, str]],
        mock_payload: dict[str, Any],
        task: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Ask the configured model for JSON.

        Returns ``(payload, degraded)``. When the provider fails at runtime, the
        deterministic payload built from real evidence is used and the outcome
        is marked degraded, so the workflow still completes and the UI can say
        exactly what happened.

        Configuration errors are different: a missing or rejected key, an
        unknown model or a refused request means the deployment is misconfigured.
        Those propagate and fail the run instead of being disguised as a
        successful deterministic analysis.
        """
        prompt = build_user_prompt(instruction=instruction, sections=sections)
        try:
            payload = ctx.llm.structured(
                task=task or self.name,
                user=prompt,
                mock_payload=mock_payload,
                agent=self.name,
            )
            merged = {**mock_payload, **payload}
            return merged, False
        except LLMConfigurationError:
            raise
        except LLMError:
            return mock_payload, True


def clamp_confidence(value: object, default: float = 0.5) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return round(min(max(number, 0.0), 1.0), 2)


def as_list(value: object, *, limit: int = 10) -> list:
    if isinstance(value, list):
        return value[:limit]
    return []
