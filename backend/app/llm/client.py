"""LLM client: prompt assembly, structured output, usage accounting.

Every call is recorded in ``llm_usage_records`` with token counts, latency and
an estimated cost. That powers the cost panel and makes spend auditable.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models.audit import LLMUsageRecord
from app.llm.base import LLMError, LLMProvider, LLMResponse, Message, parse_json_object
from app.llm.factory import get_provider
from app.llm.prompts import system_prompt, untrusted

logger = get_logger(__name__)

# USD per 1M tokens: (input, output). Kept explicit so cost is never invented.
# Only models with an authoritative published price belong here or in
# ``_DATED_PRICES``; everything else is reported as unpriced, never as free.
PRICING_SOURCE_URL = "https://ai.google.dev/gemini-api/docs/pricing"
PRICING_LAST_VERIFIED = date(2026, 12, 15)

PRICING_STATUS_PRICED = "priced"
PRICING_STATUS_UNPRICED = "unpriced"
PRICING_STATUS_ZERO_USAGE = "zero_usage"
# Provider never returned token metadata (timeout, network error, missing
# usage block). Distinct from a provider-confirmed zero-token response.
PRICING_STATUS_USAGE_UNKNOWN = "usage_unknown"

VALID_PRICING_STATUSES = frozenset(
    {
        PRICING_STATUS_PRICED,
        PRICING_STATUS_UNPRICED,
        PRICING_STATUS_ZERO_USAGE,
        PRICING_STATUS_USAGE_UNKNOWN,
    }
)

_PRICES: dict[str, tuple[float, float]] = {
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    # OpenAI list prices at the time of writing; override by extending this map
    # if the account uses a different model tier.
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    # Offline provider: no model is called, so zero spend is genuine.
    "offline-simulation": (0.0, 0.0),
}
# Official Gemini API pricing, checked 2026-12-15. The free tier is free of
# charge, but the ledger estimates list-price spend on the paid tier, which
# doubles on 2027-01-01. Tiers are matched newest first.
# https://ai.google.dev/gemini-api/docs/pricing#gemini-3.8-flash
_DATED_PRICES: dict[str, tuple[tuple[date | None, tuple[float, float]], ...]] = {
    "gemini-3.8-flash": (
        (date(2027, 1, 1), (1.50, 7.50)),
        (None, (0.75, 3.75)),
    ),
}


def normalize_model_name(model: str) -> str:
    """Normalize only the documented ``models/`` resource prefix.

    Snapshot/version suffixes are deliberately not stripped: a pinned snapshot
    can carry a different price and must stay unpriced until verified.
    """
    name = (model or "").strip()
    if name.startswith("models/"):
        name = name[len("models/") :].strip()
    return name


def _pricing_day(at: date | datetime | None) -> date:
    if at is None:
        return datetime.now(UTC).date()
    if isinstance(at, datetime):
        if at.tzinfo is None:
            return at.replace(tzinfo=UTC).date()
        return at.astimezone(UTC).date()
    return at


def price_per_million(
    model: str, *, at: date | datetime | None = None
) -> tuple[float, float] | None:
    """Return ``(input, output)`` USD per 1M tokens, or ``None`` if unknown."""
    name = normalize_model_name(model)
    if name in _PRICES:
        return _PRICES[name]
    tiers = _DATED_PRICES.get(name)
    if not tiers:
        return None
    day = _pricing_day(at)
    for effective_from, price in tiers:
        if effective_from is None or day >= effective_from:
            return price
    return None


def is_model_priced(model: str) -> bool:
    return price_per_million(model) is not None


def usage_pricing_status(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    *,
    usage_reported: bool = True,
) -> str:
    """Classify one call's accounting state.

    ``usage_reported`` must be false when the provider did not return token
    metadata; that is ``usage_unknown``, never confirmed ``zero_usage``.
    """
    if not usage_reported:
        return PRICING_STATUS_USAGE_UNKNOWN
    if max(prompt_tokens, 0) + max(completion_tokens, 0) == 0:
        return PRICING_STATUS_ZERO_USAGE
    if not is_model_priced(model):
        return PRICING_STATUS_UNPRICED
    return PRICING_STATUS_PRICED


def persisted_usage_status(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    stored_status: str | None,
) -> str:
    """Resolve status for a stored row, including legacy rows without one.

    Legacy rows predate status persistence. Nonzero token rows can still be
    classified from model pricing, but zero-token legacy rows cannot prove an
    explicit provider zero, so they fall back to ``usage_unknown``.
    """
    if stored_status in VALID_PRICING_STATUSES:
        return stored_status
    if max(prompt_tokens, 0) + max(completion_tokens, 0) > 0:
        return (
            PRICING_STATUS_PRICED
            if is_model_priced(model)
            else PRICING_STATUS_UNPRICED
        )
    return PRICING_STATUS_USAGE_UNKNOWN


def summarize_status_groups(groups: list[dict[str, Any]]) -> dict[str, int]:
    """Count usage rows per accounting state from grouped usage queries."""
    counts = {
        PRICING_STATUS_PRICED: 0,
        PRICING_STATUS_UNPRICED: 0,
        PRICING_STATUS_ZERO_USAGE: 0,
        PRICING_STATUS_USAGE_UNKNOWN: 0,
    }
    for group in groups:
        status = persisted_usage_status(
            group["model"],
            1 if group["has_tokens"] else 0,
            0,
            group["usage_status"],
        )
        counts[status] += int(group["count"])
    return counts


def rollup_pricing_status(counts: dict[str, int]) -> str:
    """Roll up per-call states, most conservative first.

    A total that includes any unknown or unpriced call is not complete, so
    ``usage_unknown`` and ``unpriced`` take precedence over priced/zero calls.
    """
    if counts.get(PRICING_STATUS_USAGE_UNKNOWN, 0) > 0:
        return PRICING_STATUS_USAGE_UNKNOWN
    if counts.get(PRICING_STATUS_UNPRICED, 0) > 0:
        return PRICING_STATUS_UNPRICED
    if counts.get(PRICING_STATUS_PRICED, 0) > 0:
        return PRICING_STATUS_PRICED
    return PRICING_STATUS_ZERO_USAGE


def status_cost_complete(counts: dict[str, int]) -> bool:
    """True only when every call is priced or provider-confirmed zero usage."""
    return (
        counts.get(PRICING_STATUS_UNPRICED, 0) == 0
        and counts.get(PRICING_STATUS_USAGE_UNKNOWN, 0) == 0
    )


def estimate_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    *,
    at: date | datetime | None = None,
) -> float | None:
    """Estimate list-price cost; returns ``None`` for an unpriced model."""
    price = price_per_million(model, at=at)
    if price is None:
        return None
    prompt_price, completion_price = price
    prompt = max(prompt_tokens, 0)
    completion = max(completion_tokens, 0)
    return round(
        (prompt / 1_000_000) * prompt_price
        + (completion / 1_000_000) * completion_price,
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
        parsed, _response = self.structured_messages(
            task=task,
            messages=messages,
            mock_payload=mock_payload,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return parsed

    def structured_messages(
        self,
        *,
        task: str,
        messages: list[Message],
        mock_payload: dict[str, Any],
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> tuple[dict[str, Any], LLMResponse]:
        """Ask for JSON using explicit messages; always record usage and cost.

        Shared by the incident agents and by code-finding investigations so
        every live provider call lands in ``llm_usage_records`` and failed
        calls are visible without exposing credentials.
        """
        # One place decides the ceiling, so a new provider cannot quietly ask
        # for more output (and spend) than the operator configured.
        token_budget = max_tokens or settings.llm_max_output_tokens
        started = time.perf_counter()
        response: LLMResponse | None = None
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
            if response is not None:
                # JSON parsing failed after the provider replied: the response
                # (and any provider-reported usage) is still authoritative.
                prompt_tokens = response.prompt_tokens
                completion_tokens = response.completion_tokens
                usage_reported = response.usage_reported
            else:
                prompt_tokens = int(getattr(exc, "prompt_tokens", 0) or 0)
                completion_tokens = int(getattr(exc, "completion_tokens", 0) or 0)
                usage_reported = bool(getattr(exc, "usage_reported", False))
            self._record(
                task,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=int((time.perf_counter() - started) * 1000),
                success=False,
                error=str(exc),
                usage_reported=usage_reported,
            )
            raise
        self._record(
            task,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            latency_ms=response.latency_ms,
            success=True,
            error=None,
            usage_reported=response.usage_reported,
        )
        return parsed, response

    def _record(
        self,
        task: str,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        success: bool,
        error: str | None,
        usage_reported: bool = True,
    ) -> None:
        prompt_tokens = max(int(prompt_tokens), 0)
        completion_tokens = max(int(completion_tokens), 0)
        status = usage_pricing_status(
            self.provider.model,
            prompt_tokens,
            completion_tokens,
            usage_reported=usage_reported,
        )
        # Never guess a cost for unknown usage. For unpriced models the cost is
        # also not an estimate, and the persisted status marks it as such.
        cost = (
            None
            if status == PRICING_STATUS_USAGE_UNKNOWN
            else estimate_cost(self.provider.model, prompt_tokens, completion_tokens)
        )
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
                # The column stays numeric for backward compatibility. The
                # persisted ``usage_status`` distinguishes unpriced/unknown
                # from genuinely free usage, so 0.0 is never proof of no cost.
                estimated_cost_usd=cost if cost is not None else 0.0,
                usage_status=status,
                success=success,
                error_message=error,
            )
        )
        self.db.flush()
        if status == PRICING_STATUS_UNPRICED:
            logger.warning(
                "llm_usage_unpriced_model",
                extra={
                    "ctx": {
                        "task": task,
                        "provider": self.provider.name,
                        "model": self.provider.model,
                    }
                },
            )
        elif status == PRICING_STATUS_USAGE_UNKNOWN:
            logger.warning(
                "llm_usage_unknown",
                extra={
                    "ctx": {
                        "task": task,
                        "provider": self.provider.name,
                        "model": self.provider.model,
                    }
                },
            )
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
