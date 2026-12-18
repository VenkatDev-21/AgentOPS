"""Gemini provider contract tests.

Everything here is offline: ``app.llm.gemini.httpx.post`` is replaced with a
recorder, so no key and no network are ever needed. The live behaviour (quota,
latency, model availability) can only be verified by an operator with a real
key; nothing in this file claims that.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings, settings
from app.core.redaction import redact
from app.db.models.audit import LLMUsageRecord
from app.llm.base import LLMConfigurationError, LLMError, Message, parse_json_object
from app.llm.client import (
    PRICING_STATUS_PRICED,
    PRICING_STATUS_UNPRICED,
    PRICING_STATUS_USAGE_UNKNOWN,
    PRICING_STATUS_ZERO_USAGE,
    LLMClient,
    build_user_prompt,
    estimate_cost,
    persisted_usage_status,
    usage_pricing_status,
)
from app.llm.factory import get_provider, provider_status, reset_provider_cache
from app.llm.gemini import GeminiProvider
from app.llm.mock import MockProvider
from tests.conftest import auth_header, login

_MODEL = "gemini-3.8-flash"
_KEY = "AIza" + "A" * 35  # shape of a Google API key (39 characters)


class Agent:
    """Minimal deterministic-fallback wrapper mirroring the retired agent base.

    Runtime ``LLMError`` degrades to the supplied mock payload; configuration
    errors always propagate.
    """

    name = "test-agent"

    def ask(self, ctx, *, instruction, sections, mock_payload):
        try:
            payload = ctx.llm.structured(
                task=self.name,
                user=build_user_prompt(instruction=instruction, sections=sections),
                mock_payload=mock_payload,
                agent=self.name,
            )
        except LLMConfigurationError:
            raise
        except LLMError:
            return dict(mock_payload), True
        return {**mock_payload, **payload}, False


# ------------------------------------------------------------------- stubs

def _request() -> httpx.Request:
    return httpx.Request("POST", f"https://generativelanguage.googleapis.com/v1beta/models/{_MODEL}")


def _body(
    text: str = '{"ok": true}',
    *,
    prompt: int = 120,
    completion: int = 30,
    finish: str = "STOP",
    thought: str | None = None,
) -> dict:
    parts: list[dict] = []
    if thought:
        # Gemini 3.x can return thinking summaries as parts flagged ``thought``.
        parts.append({"text": thought, "thought": True})
    parts.append({"text": text})
    return {
        "candidates": [{"content": {"parts": parts}, "finishReason": finish}],
        "usageMetadata": {"promptTokenCount": prompt, "candidatesTokenCount": completion},
    }


def _response(payload: dict | None = None, *, status: int = 200, text: str | None = None):
    if text is not None:
        return httpx.Response(status, text=text, request=_request())
    return httpx.Response(status, json=payload if payload is not None else _body(), request=_request())


class _Recorder:
    """Replays a script: exceptions are raised, responses are returned."""

    def __init__(self, *steps: object) -> None:
        self._steps = list(steps) or [_response()]
        self.calls: list[dict] = []

    def post(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        step = self._steps[min(len(self.calls) - 1, len(self._steps) - 1)]
        if isinstance(step, BaseException):
            raise step
        return step


def _install(monkeypatch, *steps: object) -> _Recorder:
    recorder = _Recorder(*steps)
    monkeypatch.setattr("app.llm.gemini.httpx.post", recorder.post)
    return recorder


def _provider(**kwargs) -> GeminiProvider:
    options = {"model": _MODEL, "api_key": _KEY, "timeout": 5, "max_retries": 2}
    options.update(kwargs)
    return GeminiProvider(**options)


def _messages() -> list[Message]:
    return [
        Message(role="system", content="system guardrails"),
        Message(role="user", content="analyse the incident"),
    ]


@pytest.fixture(autouse=True)
def _clear_provider_cache():
    """The factory is lru_cached; never leak a provider between tests."""
    reset_provider_cache()
    yield
    reset_provider_cache()


# ---------------------------------------------------------- provider selection

def test_provider_selection_returns_gemini_with_safe_status(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_api_key", _KEY)
    monkeypatch.setattr(settings, "llm_model", _MODEL)
    monkeypatch.setattr(settings, "llm_timeout_seconds", 30)
    reset_provider_cache()

    provider = get_provider()
    status = provider_status()

    assert isinstance(provider, GeminiProvider)
    assert provider.model == _MODEL
    assert status == {
        "provider": "gemini",
        "model": _MODEL,
        "live": True,
        "configured": True,
        "requires_api_key": True,
        "timeout_seconds": 30,
        "max_output_tokens": settings.llm_max_output_tokens,
    }
    assert _KEY not in json.dumps(status)


def test_provider_status_reports_unconfigured_gemini(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_api_key", None)
    reset_provider_cache()

    status = provider_status()

    assert status["provider"] == "gemini"
    assert status["configured"] is False
    assert status["live"] is True


def test_catalog_endpoint_reports_gemini_selected_but_unconfigured(
    monkeypatch, client, demo_accounts
):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_api_key", None)
    reset_provider_cache()

    token = login(client, **demo_accounts["engineer"])["access_token"]
    response = client.get("/api/v1/code/capabilities", headers=auth_header(token))

    assert response.status_code == 200, response.text
    capabilities = response.json()
    assert capabilities["ai_provider"] == "gemini"
    assert capabilities["ai_investigation"] is False
    assert "AIza" not in response.text


# --------------------------------------------------------------- success path

def test_gemini_success_maps_text_usage_and_request_payload(monkeypatch):
    recorder = _install(
        monkeypatch,
        _response(
            _body(
                text='{"root_cause": "connection pool exhaustion", "confidence": 0.8}',
                prompt=800,
                completion=120,
                thought="private chain of thought that must never be parsed",
            )
        ),
    )
    provider = _provider()

    response = provider.complete(_messages(), temperature=0.1, max_tokens=300)

    call = recorder.calls[0]
    assert call["url"].endswith(f"/models/{_MODEL}:generateContent")
    # The key travels in a header, never a query parameter.
    assert call["headers"]["x-goog-api-key"] == _KEY
    assert "params" not in call
    assert _KEY not in call["url"]
    payload = call["json"]
    assert payload["contents"] == [{"role": "user", "parts": [{"text": "analyse the incident"}]}]
    assert payload["systemInstruction"]["parts"][0]["text"] == "system guardrails"
    assert payload["generationConfig"] == {
        "temperature": 0.1,
        "maxOutputTokens": 300,
        "responseMimeType": "application/json",
    }

    # Thinking parts are excluded from the answer text.
    assert "chain of thought" not in response.text
    assert json.loads(response.text)["root_cause"] == "connection pool exhaustion"
    assert response.provider == "gemini"
    assert response.model == _MODEL
    assert (response.prompt_tokens, response.completion_tokens) == (800, 120)
    assert response.total_tokens == 920
    assert response.raw == {"finish_reason": "STOP"}
    assert _KEY not in json.dumps(response.raw)


# ------------------------------------------------------------ configuration

def test_gemini_missing_api_key_raises_without_any_network_call(monkeypatch):
    recorder = _install(monkeypatch)  # would succeed if it were ever called
    provider = GeminiProvider(model=_MODEL, api_key=None)

    with pytest.raises(LLMConfigurationError, match="LLM_API_KEY"):
        provider.complete(_messages())

    assert recorder.calls == []


def test_gemini_blank_api_key_is_treated_as_missing(monkeypatch):
    recorder = _install(monkeypatch)
    provider = GeminiProvider(model=_MODEL, api_key="   ")

    with pytest.raises(LLMConfigurationError, match="LLM_API_KEY"):
        provider.complete(_messages())

    assert recorder.calls == []


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_gemini_rejected_request_is_configuration_error_and_not_retried(monkeypatch, status):
    recorder = _install(
        monkeypatch,
        _response({"error": {"message": "API key not valid"}}, status=status),
    )
    provider = _provider(max_retries=2)

    with pytest.raises(LLMConfigurationError, match="check LLM_API_KEY and LLM_MODEL"):
        provider.complete(_messages())

    assert len(recorder.calls) == 1  # configuration errors are never retried


# ---------------------------------------------------------------- transients

def test_gemini_rate_limit_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setattr("app.llm.base.time.sleep", lambda *_: None)
    recorder = _install(monkeypatch, _response({"error": {}}, status=429), _response())

    response = _provider().complete(_messages())

    assert response.text
    assert len(recorder.calls) == 2


def test_gemini_rate_limit_exhausts_retries(monkeypatch):
    monkeypatch.setattr("app.llm.base.time.sleep", lambda *_: None)
    recorder = _install(monkeypatch, _response({"error": {}}, status=429))

    with pytest.raises(LLMError, match="429"):
        _provider(max_retries=1).complete(_messages())

    assert len(recorder.calls) == 2


def test_gemini_server_error_is_transient_and_retried(monkeypatch):
    monkeypatch.setattr("app.llm.base.time.sleep", lambda *_: None)
    recorder = _install(monkeypatch, _response({"error": {}}, status=503), _response())

    _provider().complete(_messages())

    assert len(recorder.calls) == 2


def test_gemini_timeout_raises_llm_error(monkeypatch):
    _install(monkeypatch, httpx.ReadTimeout("slow"))

    with pytest.raises(LLMError, match="timed out"):
        _provider(max_retries=0).complete(_messages())


def test_gemini_network_failure_raises_llm_error(monkeypatch):
    _install(monkeypatch, httpx.ConnectError("connection refused"))

    with pytest.raises(LLMError, match="Could not reach"):
        _provider(max_retries=0).complete(_messages())


# -------------------------------------------------------------- bad responses

def test_gemini_blocked_prompt_raises_llm_error(monkeypatch):
    _install(monkeypatch, _response({"promptFeedback": {"blockReason": "SAFETY"}}))

    with pytest.raises(LLMError, match="SAFETY"):
        _provider(max_retries=0).complete(_messages())


def test_gemini_thought_only_completion_is_an_error(monkeypatch):
    _install(
        monkeypatch,
        _response(
            {
                "candidates": [
                    {
                        "content": {"parts": [{"text": "thinking", "thought": True}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {},
            }
        ),
    )

    with pytest.raises(LLMError, match="empty completion"):
        _provider(max_retries=0).complete(_messages())


def test_gemini_malformed_body_raises_llm_error(monkeypatch):
    _install(monkeypatch, _response(text="<html>not json</html>"))

    with pytest.raises(LLMError, match="malformed response body"):
        _provider(max_retries=0).complete(_messages())


def test_gemini_malformed_model_output_is_rejected_by_the_parser(monkeypatch):
    _install(monkeypatch, _response(_body(text="this is not json at all")))

    response = _provider(max_retries=0).complete(_messages())

    with pytest.raises(LLMError, match="JSON"):
        parse_json_object(response.text)


# ------------------------------------------------------- structured call + db

def test_structured_call_records_usage_and_priced_cost(db, monkeypatch):
    _install(
        monkeypatch,
        _response(
            _body(text='{"root_cause": "pool exhaustion", "confidence": 0.8}', prompt=400, completion=60)
        ),
    )
    client = LLMClient(db, organization_id=None, agent_name="root_cause", provider=_provider())

    parsed = client.structured(task="unit-test", user="analyse", mock_payload={"fallback": True})

    assert parsed["root_cause"] == "pool exhaustion"
    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.provider == "gemini"
    assert record.model == _MODEL
    assert record.operation == "unit-test"
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (400, 60, 460)
    assert record.success is True
    # The configured model has authoritative paid-tier list pricing; the
    # ledger estimates list-price spend rather than reporting it as unpriced.
    assert record.estimated_cost_usd == estimate_cost(_MODEL, 400, 60)
    assert record.estimated_cost_usd > 0
    assert record.usage_status == PRICING_STATUS_PRICED
    assert usage_pricing_status(record.model, record.prompt_tokens, record.completion_tokens) == (
        PRICING_STATUS_PRICED
    )


def test_gemini_explicit_zero_usage_metadata_records_zero_usage(db, monkeypatch):
    _install(
        monkeypatch,
        _response(_body(text='{"summary": "no usage reported"}', prompt=0, completion=0)),
    )
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=_provider())

    parsed = client.structured(task="unit-test", user="analyse", mock_payload={})

    assert parsed["summary"] == "no usage reported"
    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is True
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (0, 0, 0)
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_ZERO_USAGE
    assert persisted_usage_status(
        record.model, record.prompt_tokens, record.completion_tokens, record.usage_status
    ) == PRICING_STATUS_ZERO_USAGE


def test_gemini_absent_usage_metadata_records_usage_unknown_not_zero(db, monkeypatch):
    payload = {
        "candidates": [
            {"content": {"parts": [{"text": '{"summary": "no metadata"}'}]}, "finishReason": "STOP"}
        ]
    }
    _install(monkeypatch, _response(payload))
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=_provider())

    parsed = client.structured(task="unit-test", user="analyse", mock_payload={})

    assert parsed["summary"] == "no metadata"
    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is True
    assert record.total_tokens == 0
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_USAGE_UNKNOWN
    assert persisted_usage_status(
        record.model, record.prompt_tokens, record.completion_tokens, record.usage_status
    ) == PRICING_STATUS_USAGE_UNKNOWN


def test_gemini_malformed_json_failure_retains_reported_usage(db, monkeypatch):
    _install(
        monkeypatch,
        _response(_body(text="this is not json at all", prompt=400, completion=60)),
    )
    client = LLMClient(
        db, organization_id=None, agent_name="root_cause", provider=_provider(max_retries=0)
    )

    with pytest.raises(LLMError, match="JSON"):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (400, 60, 460)
    assert record.estimated_cost_usd == estimate_cost(_MODEL, 400, 60)
    assert record.estimated_cost_usd > 0
    assert _KEY not in (record.error_message or "")
    assert record.usage_status == PRICING_STATUS_PRICED
    assert usage_pricing_status(record.model, record.prompt_tokens, record.completion_tokens) == (
        PRICING_STATUS_PRICED
    )


def test_gemini_timeout_records_usage_unknown_not_zero(db, monkeypatch):
    _install(monkeypatch, httpx.ReadTimeout("slow"))
    client = LLMClient(
        db, organization_id=None, agent_name="intake", provider=_provider(max_retries=0)
    )

    with pytest.raises(LLMError, match="timed out"):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert record.total_tokens == 0
    # Numeric cost stays 0.0 for backward compatibility, but the persisted
    # status proves it is unknown usage rather than a confirmed zero.
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_USAGE_UNKNOWN
    assert "timed out" in (record.error_message or "")
    assert _KEY not in (record.error_message or "")
    assert persisted_usage_status(
        record.model, record.prompt_tokens, record.completion_tokens, record.usage_status
    ) == PRICING_STATUS_USAGE_UNKNOWN


def test_gemini_network_failure_records_usage_unknown_not_zero(db, monkeypatch):
    _install(monkeypatch, httpx.ConnectError("connection refused"))
    client = LLMClient(
        db, organization_id=None, agent_name="intake", provider=_provider(max_retries=0)
    )

    with pytest.raises(LLMError, match="Could not reach"):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert record.total_tokens == 0
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_USAGE_UNKNOWN


def test_gemini_failed_response_with_usage_metadata_preserves_usage(db, monkeypatch):
    _install(
        monkeypatch,
        _response(
            {
                "promptFeedback": {"blockReason": "SAFETY"},
                "usageMetadata": {"promptTokenCount": 250, "candidatesTokenCount": 0},
            }
        ),
    )
    client = LLMClient(
        db, organization_id=None, agent_name="intake", provider=_provider(max_retries=0)
    )

    with pytest.raises(LLMError, match="SAFETY"):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (250, 0, 250)
    assert record.estimated_cost_usd == estimate_cost(_MODEL, 250, 0)
    assert record.estimated_cost_usd > 0
    assert record.usage_status == PRICING_STATUS_PRICED


def test_gemini_retry_accumulates_failed_response_usage(db, monkeypatch):
    monkeypatch.setattr("app.llm.base.time.sleep", lambda *_: None)
    blocked = {
        "promptFeedback": {"blockReason": "SAFETY"},
        "usageMetadata": {"promptTokenCount": 250, "candidatesTokenCount": 0},
    }
    _install(monkeypatch, _response(blocked), _response(blocked))
    client = LLMClient(
        db, organization_id=None, agent_name="intake", provider=_provider(max_retries=1)
    )

    with pytest.raises(LLMError):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert record.total_tokens == 500
    assert record.usage_status == PRICING_STATUS_PRICED


def test_gemini_unknown_model_pricing_with_known_usage_is_unpriced(db, monkeypatch):
    unpriced_model = "gemini-3.8-flash-unlisted-snapshot"
    _install(
        monkeypatch,
        _response(_body(text='{"summary": "priced?"}', prompt=400, completion=60)),
    )
    client = LLMClient(
        db,
        organization_id=None,
        agent_name="intake",
        provider=_provider(model=unpriced_model),
    )

    parsed = client.structured(task="unit-test", user="analyse", mock_payload={})

    assert parsed["summary"] == "priced?"
    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.model == unpriced_model
    assert record.success is True
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (400, 60, 460)
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_UNPRICED


def test_failed_call_is_recorded_without_leaking_the_key(db, monkeypatch):
    _install(monkeypatch, _response({"error": {"message": "API key not valid"}}, status=400))
    client = LLMClient(db, organization_id=None, provider=_provider(max_retries=0))

    with pytest.raises(LLMConfigurationError) as excinfo:
        client.structured(task="unit-test", user="analyse", mock_payload={})

    assert _KEY not in str(excinfo.value)
    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert record.error_message
    assert _KEY not in record.error_message


# ------------------------------------------------------------------- policies

class _FailingClient:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def structured(self, **_kwargs):
        raise self._error


def test_agent_degrades_on_gemini_runtime_error_but_not_on_config_error():
    degraded_ctx = SimpleNamespace(llm=_FailingClient(LLMError("Gemini transient error 503")))
    payload, degraded = Agent().ask(
        degraded_ctx,
        instruction="analyse",
        sections=[("evidence", "real database rows")],
        mock_payload={"root_cause": "known from evidence"},
    )
    assert degraded is True
    assert payload == {"root_cause": "known from evidence"}

    broken_ctx = SimpleNamespace(
        llm=_FailingClient(LLMConfigurationError("LLM_API_KEY is not set."))
    )
    with pytest.raises(LLMConfigurationError):
        Agent().ask(broken_ctx, instruction="analyse", sections=[], mock_payload={"root_cause": "x"})


def test_production_refuses_gemini_without_a_key():
    configuration = Settings(
        app_env="production",
        debug=False,
        secret_key="p" * 40,
        database_url="postgresql+psycopg://user:pass@db:5432/agentops",
        llm_provider="gemini",
        llm_api_key=None,
    )

    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        configuration.validate_runtime()


def test_production_accepts_gemini_with_a_key():
    configuration = Settings(
        app_env="production",
        debug=False,
        secret_key="p" * 40,
        database_url="postgresql+psycopg://user:pass@db:5432/agentops",
        llm_provider="gemini",
        llm_api_key=_KEY,
    )

    configuration.validate_runtime()


# ------------------------------------------------------------------ redaction

def test_google_api_keys_are_redacted_before_storage_or_prompts():
    assignment = redact(f"export LLM_API_KEY={_KEY}")
    bare = redact(f"the key is {_KEY} and it should not survive")

    assert _KEY not in assignment.text
    assert _KEY not in bare.text
    assert assignment.counts.get("google_api_key") == 1
    assert bare.counts.get("google_api_key") == 1
    assert "[REDACTED:google_api_key]" in bare.text


def test_redaction_ignores_short_google_like_words():
    text = "AIza short not a key"

    assert redact(text).text == text


def test_google_express_keys_are_redacted():
    # Vertex express-mode keys (accepted by the Gemini API) are AQ.-prefixed and
    # are not matched by the 39-character AIza pattern.
    express = "AQ." + "Ab8RN6" + "x" * 40

    assignment = redact(f"export LLM_API_KEY={express}")
    bare = redact(f"key {express} end")

    assert express not in assignment.text
    assert express not in bare.text
    assert assignment.counts.get("google_express_key") == 1
    assert bare.counts.get("google_express_key") == 1


def test_redaction_ignores_short_aq_prefixed_words():
    text = "AQ. short is not a key"

    assert redact(text).text == text


# ------------------------------------------------------------------ mock mode

def test_mock_provider_is_unaffected_by_the_gemini_changes(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "mock")
    reset_provider_cache()

    provider = get_provider()
    response = provider.complete(
        [Message(role="user", content="hello")],
        mock_payload={"root_cause": "pool exhaustion"},
    )

    assert isinstance(provider, MockProvider)
    assert json.loads(response.text)["root_cause"] == "pool exhaustion"
    assert response.provider == "mock"
