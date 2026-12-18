"""OpenAI provider built on the official SDK and the Responses API.

Why the Responses API and not Chat Completions: it returns a single, typed
output for one stateless request (``store=False``), exposes token usage that the
cost ledger already understands, and keeps the vendor-specific surface in this
module only. Agents never import the SDK; they talk to ``LLMProvider``.

Failure policy (matches the existing providers):

* configuration problems (missing/invalid key, unknown model, refused request)
  raise ``LLMConfigurationError`` and are never retried, because repeating an
  authentication or model error only burns time;
* transient problems (rate limits, timeouts, connection resets, 5xx) raise
  ``LLMError`` so ``LLMProvider.complete`` applies the shared backoff policy;
* an incomplete or empty completion raises ``LLMError`` instead of returning
  partial JSON that would look like a valid analysis.

Nothing here logs, stores or returns the API key. ``raw`` carries only the
response id and status.
"""

from __future__ import annotations

import time
from typing import Any

from app.llm.base import (
    LLMConfigurationError,
    LLMError,
    LLMProvider,
    LLMResponse,
    Message,
)


def _detail(error: object, *, limit: int = 300) -> str:
    """A bounded, single-line description. Never includes request headers."""
    message = getattr(error, "message", None) or error
    text = " ".join(str(message).split())
    return text[:limit] or "no further detail"


def _extract_usage(response: Any) -> tuple[int, int, bool]:
    """Return ``(prompt, completion, reported)`` from the SDK response."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0, False
    if isinstance(usage, dict):
        if "input_tokens" not in usage and "output_tokens" not in usage:
            return 0, 0, False
        return (
            int(usage.get("input_tokens") or 0),
            int(usage.get("output_tokens") or 0),
            True,
        )
    if not (hasattr(usage, "input_tokens") or hasattr(usage, "output_tokens")):
        return 0, 0, False
    return (
        int(getattr(usage, "input_tokens", 0) or 0),
        int(getattr(usage, "output_tokens", 0) or 0),
        True,
    )


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        timeout: int = 60,
        max_retries: int = 2,
        base_url: str | None = None,
        max_output_tokens: int = 1200,
        sdk_client: Any | None = None,
    ) -> None:
        super().__init__(model=model, api_key=api_key, timeout=timeout, max_retries=max_retries)
        self.base_url = (base_url or "").strip() or None
        self.max_output_tokens = max(int(max_output_tokens or 0), 0)
        # Injected by tests so the suite never needs a key or the network.
        self._client = sdk_client

    # ----------------------------------------------------------------- client
    @staticmethod
    def _sdk():
        try:
            import openai
        except ImportError as exc:  # pragma: no cover - dependency is pinned
            raise LLMConfigurationError(
                "The openai package is not installed. Install backend requirements."
            ) from exc
        return openai

    def _ensure_client(self):
        if self._client is not None:
            return self._client
        if not (self.api_key and self.api_key.strip()):
            raise LLMConfigurationError(
                "OPENAI_API_KEY is not set. Define it or use LLM_PROVIDER=mock."
            )
        openai = self._sdk()
        self._client = openai.OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout,
            # The base class owns retries/backoff; leaving SDK retries on would
            # multiply the attempt count and the spend.
            max_retries=0,
        )
        return self._client

    # ------------------------------------------------------------------ invoke
    def _invoke(
        self,
        messages: list[Message],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> LLMResponse:
        openai = self._sdk()
        client = self._ensure_client()

        instructions = "\n\n".join(m.content for m in messages if m.role == "system").strip()
        input_items = [
            {"role": message.role, "content": message.content}
            for message in messages
            if message.role != "system"
        ]

        requested = max(int(max_tokens or 0), 1)
        cap = min(requested, self.max_output_tokens) if self.max_output_tokens else requested
        payload: dict[str, Any] = {
            "model": self.model,
            "input": input_items,
            "temperature": temperature,
            "max_output_tokens": max(cap, 1),
            # Stateless by design: no conversation is retained server-side.
            "store": False,
        }
        if instructions:
            payload["instructions"] = instructions
        if json_mode:
            payload["text"] = {"format": {"type": "json_object"}}

        started = time.perf_counter()
        try:
            response = client.responses.create(**payload)
        except openai.AuthenticationError as exc:
            raise LLMConfigurationError(
                "OpenAI rejected OPENAI_API_KEY (401). Check the key, its project and its "
                f"permissions: {_detail(exc)}"
            ) from exc
        except (openai.BadRequestError, openai.NotFoundError) as exc:
            raise LLMConfigurationError(
                f"OpenAI rejected the request configuration: {_detail(exc)}"
            ) from exc
        except openai.RateLimitError as exc:
            raise LLMError(f"OpenAI rate limit or quota exceeded: {_detail(exc)}") from exc
        except openai.APITimeoutError as exc:
            raise LLMError(f"OpenAI request timed out after {self.timeout}s.") from exc
        except openai.APIConnectionError as exc:
            raise LLMError(f"Could not reach the OpenAI API: {_detail(exc)}") from exc
        except openai.APIStatusError as exc:
            status = int(getattr(exc, "status_code", 0) or 0)
            if status == 429 or status >= 500:
                raise LLMError(f"OpenAI transient error {status}: {_detail(exc)}") from exc
            raise LLMConfigurationError(
                f"OpenAI request failed ({status or 'unknown'}): {_detail(exc)}"
            ) from exc
        except openai.APIError as exc:
            raise LLMError(f"OpenAI SDK error: {_detail(exc)}") from exc

        # Extract usage first so error/incomplete/empty responses that still
        # carry provider token metadata keep that usage on the raised error.
        prompt_tokens, completion_tokens, usage_reported = _extract_usage(response)
        if getattr(response, "error", None):
            raise LLMError(
                f"OpenAI returned an error response: {_detail(response.error)}",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                usage_reported=usage_reported,
            )

        status = getattr(response, "status", None)
        if status == "incomplete":
            reason = getattr(getattr(response, "incomplete_details", None), "reason", None)
            raise LLMError(
                "OpenAI response was incomplete "
                f"(reason: {reason or 'unknown'}); raise LLM_MAX_OUTPUT_TOKENS.",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                usage_reported=usage_reported,
            )

        text = (getattr(response, "output_text", "") or "").strip()
        if not text:
            raise LLMError(
                f"OpenAI returned no text (status: {status or 'unknown'}). "
                "The model may have refused the request.",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                usage_reported=usage_reported,
            )

        return LLMResponse(
            text=text,
            provider=self.name,
            model=str(getattr(response, "model", self.model) or self.model),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=int((time.perf_counter() - started) * 1000),
            raw={"response_id": str(getattr(response, "id", "") or ""), "status": status},
            usage_reported=usage_reported,
        )


__all__ = ["OpenAIProvider"]
