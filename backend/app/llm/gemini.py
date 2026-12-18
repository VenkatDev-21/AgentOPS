"""Gemini provider using the public REST API over httpx.

No vendor SDK is required: the payload shape is stable and documented, and
keeping it in one module makes it obvious what leaves the process.

Failure policy (same as the other providers):

* Configuration problems (missing/invalid key, unknown model, rejected
  request) raise ``LLMConfigurationError`` and are never retried. An operator
  error must fail loudly, not look like deterministic output.
* Transient problems (429 quota, 5xx, timeout, network) raise ``LLMError`` so
  the base class retries with backoff; when the budget is spent the agent
  degrades explicitly (``llm_degraded`` + timeline event).
"""

from __future__ import annotations

import httpx

from app.llm.base import LLMConfigurationError, LLMError, LLMProvider, LLMResponse, Message

_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# 429 quota and 5xx are transient; anything else in the 4xx range means the
# request/key/model is wrong and retrying can only waste quota.
_TRANSIENT_STATUS = {429, 500, 502, 503, 504}


def _extract_usage(body: dict) -> tuple[int, int, bool]:
    """Return ``(prompt, completion, reported)`` from Gemini metadata.

    Usage is only considered reported when ``usageMetadata`` actually carries a
    token count key. An absent or empty block must stay unknown, not zero.
    """
    usage = body.get("usageMetadata")
    if not isinstance(usage, dict):
        return 0, 0, False
    if "promptTokenCount" not in usage and "candidatesTokenCount" not in usage:
        return 0, 0, False
    return (
        int(usage.get("promptTokenCount") or 0),
        int(usage.get("candidatesTokenCount") or 0),
        True,
    )


class GeminiProvider(LLMProvider):
    name = "gemini"

    def _invoke(
        self,
        messages: list[Message],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> LLMResponse:
        if not (self.api_key and self.api_key.strip()):
            raise LLMConfigurationError(
                "LLM_API_KEY is not set. Configure a Gemini key or use LLM_PROVIDER=mock."
            )

        system_parts = [m.content for m in messages if m.role == "system"]
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
            if m.role != "system"
        ]
        payload: dict = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"

        url = _ENDPOINT.format(model=self.model)
        try:
            # The key travels in a header, never the URL: query strings end up in
            # proxy and server access logs.
            response = httpx.post(
                url,
                json=payload,
                timeout=self.timeout,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.api_key,
                },
            )
        except httpx.TimeoutException as exc:
            raise LLMError(f"Gemini request timed out after {self.timeout}s.") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach the Gemini API: {exc}") from exc

        if response.status_code in _TRANSIENT_STATUS:
            raise LLMError(f"Gemini transient error {response.status_code}: {response.text[:300]}")
        if response.status_code >= 400:
            raise LLMConfigurationError(
                f"Gemini rejected the request ({response.status_code}); check "
                f"LLM_API_KEY and LLM_MODEL: {response.text[:300]}"
            )

        try:
            body = response.json()
        except ValueError as exc:
            raise LLMError("Gemini returned a malformed response body.") from exc
        if not isinstance(body, dict):
            raise LLMError("Gemini returned an unexpected response shape.")

        # Parse usage before validating candidates: a failed or empty response
        # can still have consumed provider tokens that must be preserved.
        prompt_tokens, completion_tokens, usage_reported = _extract_usage(body)
        candidates = body.get("candidates") or []
        if not candidates:
            reason = (body.get("promptFeedback") or {}).get("blockReason", "unknown")
            raise LLMError(
                f"Gemini returned no candidates (reason: {reason}).",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                usage_reported=usage_reported,
            )
        candidate = candidates[0]
        finish_reason = candidate.get("finishReason")
        # Gemini 3.x models return thinking summaries as parts flagged
        # ``thought: true``. Joining them into the answer would corrupt the
        # structured JSON the agents parse, so they are skipped.
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(
            part.get("text", "") for part in parts if not part.get("thought")
        ).strip()
        if not text:
            raise LLMError(
                f"Gemini returned an empty completion (finish reason: {finish_reason or 'unknown'}).",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                usage_reported=usage_reported,
            )

        return LLMResponse(
            text=text,
            provider=self.name,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            raw={"finish_reason": finish_reason},
            usage_reported=usage_reported,
        )
