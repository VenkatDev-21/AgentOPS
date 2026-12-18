"""Offline provider.

This provider exists so the platform is fully runnable without a paid API key
and so tests never depend on the network. It does not reason: the payload comes
from the calling agent, which builds it from evidence already in the database.
Every surface that shows agent output records ``provider="mock"`` so nobody
can mistake it for a live model.
"""

from __future__ import annotations

import json
import time
from typing import Any

from app.llm.base import LLMProvider, LLMResponse, Message, estimate_tokens

_GENERIC = {
    "summary": "Offline simulation: no model was called.",
    "confidence": 0.0,
}


class MockProvider(LLMProvider):
    name = "mock"

    def _invoke(
        self,
        messages: list[Message],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> LLMResponse:
        # ``mock_payload`` is injected by LLMClient via ``self._pending_payload``
        # because the abstract signature stays vendor-shaped.
        payload = getattr(self, "_pending_payload", None) or _GENERIC
        text = json.dumps(payload, indent=2, default=str) if json_mode else str(payload)
        prompt_tokens = sum(estimate_tokens(message.content) for message in messages)
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model or "offline-simulation",
            prompt_tokens=prompt_tokens,
            completion_tokens=estimate_tokens(text),
            latency_ms=1,
            raw={"simulated": True},
            usage_reported=True,
        )

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1200,
        json_mode: bool = True,
        mock_payload: dict[str, Any] | None = None,
    ) -> LLMResponse:
        self._pending_payload = mock_payload
        started = time.perf_counter()
        try:
            return self._invoke(
                messages, temperature=temperature, max_tokens=max_tokens, json_mode=json_mode
            )
        finally:
            self.latency_ms = int((time.perf_counter() - started) * 1000)
