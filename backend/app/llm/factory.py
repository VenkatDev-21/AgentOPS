"""Provider selection from configuration."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import settings
from app.llm.base import LLMProvider
from app.llm.gemini import GeminiProvider
from app.llm.mock import MockProvider
from app.llm.ollama import OllamaProvider
from app.llm.openai_provider import OpenAIProvider


@lru_cache
def get_provider() -> LLMProvider:
    """Return the configured provider (cached for the process lifetime)."""
    if settings.llm_provider == "openai":
        return OpenAIProvider(
            model=settings.openai_model,
            api_key=settings.openai_api_key,
            timeout=settings.openai_timeout_seconds,
            max_retries=settings.llm_max_retries,
            base_url=settings.openai_base_url,
            max_output_tokens=settings.llm_max_output_tokens,
        )
    common = {
        "model": settings.llm_model,
        "api_key": settings.llm_api_key,
        "timeout": settings.llm_timeout_seconds,
        "max_retries": settings.llm_max_retries,
    }
    if settings.llm_provider == "gemini":
        return GeminiProvider(**common)
    if settings.llm_provider == "ollama":
        return OllamaProvider(
            model=settings.llm_model or "llama3.1",
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
    return MockProvider(model="offline-simulation", max_retries=0)


def reset_provider_cache() -> None:
    get_provider.cache_clear()


def provider_status() -> dict[str, object]:
    """Safe provider metadata for the UI. Never contains credentials."""
    provider = get_provider()
    if provider.name == "openai":
        configured = settings.openai_configured
        timeout = settings.openai_timeout_seconds
    elif provider.name == "gemini":
        configured = settings.gemini_configured
        timeout = settings.llm_timeout_seconds
    else:
        configured = True
        timeout = settings.llm_timeout_seconds
    return {
        "provider": provider.name,
        "model": provider.model,
        "live": provider.name != "mock",
        "configured": configured,
        "requires_api_key": provider.name in {"openai", "gemini"},
        "timeout_seconds": timeout,
        "max_output_tokens": settings.llm_max_output_tokens,
    }
