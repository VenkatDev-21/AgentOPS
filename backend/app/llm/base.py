"""Provider-independent LLM contract.

The product never imports a vendor SDK directly. Agents talk to this interface,
which means switching from Gemini to Ollama (or to the offline mock) is a
configuration change, not a code change.

``mock_payload`` deserves an explanation: when ``LLM_PROVIDER=mock`` the
provider replays a payload the calling agent computed from *real* evidence in
the database. That keeps the whole workflow runnable offline and makes tests
deterministic. It is clearly labelled as a simulation everywhere it surfaces.
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["system", "user", "assistant"]


class LLMError(RuntimeError):
    """Raised when a provider fails after all retries.

    ``usage_reported`` is true only when the provider itself returned token
    metadata. A timeout or network error leaves it false, which downstream
    accounting records as ``usage_unknown`` instead of confirmed zero usage.
    """

    def __init__(
        self,
        message: str,
        *,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        usage_reported: bool = False,
    ) -> None:
        super().__init__(message)
        self.prompt_tokens = max(int(prompt_tokens), 0)
        self.completion_tokens = max(int(completion_tokens), 0)
        self.usage_reported = bool(usage_reported)


class LLMConfigurationError(LLMError):
    """Raised when the configured provider cannot be used (missing key, ...)."""


@dataclass(slots=True)
class Message:
    role: Role
    content: str

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass(slots=True)
class LLMResponse:
    text: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)
    # False unless the provider explicitly returned usage metadata. Defaulting
    # to False keeps unknown usage from being mistaken for confirmed zero.
    usage_reported: bool = False

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


def estimate_tokens(text: str) -> int:
    """Cheap, conservative token estimate (≈4 characters per token)."""
    return max(1, len(text) // 4)


class LLMProvider(ABC):
    name: str = "base"

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        timeout: int = 60,
        max_retries: int = 2,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries

    @abstractmethod
    def _invoke(
        self,
        messages: list[Message],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> LLMResponse:
        """Single provider call. Must not implement retries."""

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1200,
        json_mode: bool = True,
        mock_payload: dict[str, Any] | None = None,
    ) -> LLMResponse:
        """Call the provider with bounded retries and exponential backoff."""
        last_error: Exception | None = None
        accumulated_prompt = 0
        accumulated_completion = 0
        unreported_failure = False
        for attempt in range(self.max_retries + 1):
            started = time.perf_counter()
            try:
                response = self._invoke(
                    messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    json_mode=json_mode,
                )
                if response.latency_ms == 0:
                    response.latency_ms = int((time.perf_counter() - started) * 1000)
                # A failed attempt may still have consumed tokens the provider
                # reported. Carry them forward, and mark the aggregate unknown
                # when any attempt had no usage metadata.
                response.prompt_tokens += accumulated_prompt
                response.completion_tokens += accumulated_completion
                if unreported_failure:
                    response.usage_reported = False
                return response
            except LLMConfigurationError:
                raise
            except LLMError as exc:
                last_error = exc
                if getattr(exc, "usage_reported", False):
                    accumulated_prompt += max(int(getattr(exc, "prompt_tokens", 0) or 0), 0)
                    accumulated_completion += max(
                        int(getattr(exc, "completion_tokens", 0) or 0), 0
                    )
                else:
                    unreported_failure = True
            if attempt < self.max_retries:
                time.sleep(0.5 * (2**attempt))
        raise LLMError(
            f"{self.name} failed after {self.max_retries + 1} attempts: {last_error}",
            prompt_tokens=accumulated_prompt,
            completion_tokens=accumulated_completion,
            usage_reported=not unreported_failure,
        )


def parse_json_object(text: str) -> dict[str, Any]:
    """Extract a JSON object from a model reply.

    Models sometimes wrap JSON in prose or a fenced code block even when asked
    for pure JSON. This tolerates that without silently inventing structure.
    """
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = candidate.strip("`")
        if candidate.lower().startswith("json"):
            candidate = candidate[4:]
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise LLMError("Model response did not contain a JSON object.") from None
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"Model response was not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise LLMError("Model response was not a JSON object.")
    return parsed
