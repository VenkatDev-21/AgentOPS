"""Local Ollama provider (``/api/chat``), for fully local inference."""

from __future__ import annotations

import os

import httpx

from app.llm.base import LLMError, LLMProvider, LLMResponse, Message


class OllamaProvider(LLMProvider):
    name = "ollama"

    def _invoke(
        self,
        messages: list[Message],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> LLMResponse:
        base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        payload: dict = {
            "model": self.model,
            "messages": [m.as_dict() for m in messages],
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if json_mode:
            payload["format"] = "json"
        try:
            response = httpx.post(f"{base_url}/api/chat", json=payload, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama request failed: {exc}") from exc
        if response.status_code >= 400:
            raise LLMError(f"Ollama rejected the request ({response.status_code}): {response.text[:300]}")

        body = response.json()
        prompt_tokens = int(body.get("prompt_eval_count") or 0)
        completion_tokens = int(body.get("eval_count") or 0)
        usage_reported = "prompt_eval_count" in body or "eval_count" in body
        text = (body.get("message") or {}).get("content", "").strip()
        if not text:
            raise LLMError(
                "Ollama returned an empty completion.",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                usage_reported=usage_reported,
            )
        return LLMResponse(
            text=text,
            provider=self.name,
            model=body.get("model", self.model),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            usage_reported=usage_reported,
        )
