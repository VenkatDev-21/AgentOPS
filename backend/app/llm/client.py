"""LLM client: prompt assembly, structured output, usage accounting.

Every call is recorded in ``llm_usage_records`` with token counts, latency and
an estimated cost. That powers the cost panel and makes spend auditable.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models.audit import LLMUsageRecord
from app.llm.base import LLMError, LLMProvider, Message, parse_json_object
from app.llm.factory import get_provider
from app.llm.prompts import system_prompt, untrusted

logger = get_logger(__name__)

# USD per 1M tokens: (input, output). Kept explicit so cost is never invented.
# An unknown model records 0.00 instead of a guessed price.
_PRICES: dict[str, tuple[float, float]] = {
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    # OpenAI list prices at the time of writing; override by extending this map
    # if the account uses a different model tier.
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}
_DEFAULT_PRICE = (0.0, 0.0)


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    prompt_price, completion_price = _PRICES.get(model, _DEFAULT_PRICE)
    return round(
        (prompt_tokens / 1_000_000) * prompt_price
        + (completion_tokens / 1_000_000) * completion_price,
        8,
    )


class LLMClient:
    """Bound to one organisation (and optionally one run/step)."""

    def __init__(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID | None,
        agent_run_id: uuid.UUID | None = None,
        agent_step_id: uuid.UUID | None = None,
        agent_name: str | None = None,
        provider: LLMProvider | None = None,
    ) -> None:
        self.db = db
        self.organization_id = organization_id
        self.agent_run_id = agent_run_id
        self.agent_step_id = agent_step_id
        self.agent_name = agent_name
        self.provider = provider or get_provider()

    def structured(
        self,
        *,
        task: str,
        user: str,
        mock_payload: dict[str, Any],
        agent: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Ask for JSON and return it parsed. Raises ``LLMError`` on failure."""
        messages = [
            Message(role="system", content=system_prompt(agent or self.agent_name or "assistant")),
            Message(role="user", content=user),
        ]
        # One place decides the ceiling, so a new provider cannot quietly ask
        # for more output (and spend) than the operator configured.
        token_budget = max_tokens or settings.llm_max_output_tokens
        started = time.perf_counter()
        response = None
        try:
            response = self.provider.complete(
                messages,
                temperature=temperature,
                max_tokens=token_budget,
                json_mode=True,
                mock_payload=mock_payload,
            )
            parsed = parse_json_object(response.text)
        except LLMError as exc:
            self._record(
                task,
                prompt_tokens=response.prompt_tokens if response else 0,
                completion_tokens=response.completion_tokens if response else 0,
                latency_ms=int((time.perf_counter() - started) * 1000),
                success=False,
                error=str(exc),
            )
            raise
        self._record(
            task,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            latency_ms=response.latency_ms,
            success=True,
            error=None,
        )
        return parsed

    def _record(
        self,
        task: str,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        success: bool,
        error: str | None,
    ) -> None:
        self.db.add(
            LLMUsageRecord(
                organization_id=self.organization_id,
                agent_run_id=self.agent_run_id,
                agent_step_id=self.agent_step_id,
                agent_name=self.agent_name,
                provider=self.provider.name,
                model=self.provider.model,
                operation=task,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
                latency_ms=latency_ms,
                estimated_cost_usd=estimate_cost(
                    self.provider.model, prompt_tokens, completion_tokens
                ),
                success=success,
                error_message=error,
            )
        )
        self.db.flush()
        if not success:
            logger.warning(
                "llm_call_failed",
                extra={"ctx": {"task": task, "provider": self.provider.name, "error": error}},
            )


def build_user_prompt(*, instruction: str, sections: list[tuple[str, str]]) -> str:
    """Compose an instruction plus labelled untrusted sections."""
    parts = [instruction.strip(), ""]
    for label, content in sections:
        parts.append(untrusted(label, content))
        parts.append("")
    return "\n".join(parts).strip()
