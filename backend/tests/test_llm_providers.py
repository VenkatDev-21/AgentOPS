"""LLM provider contract tests: mock, OpenAI, selection, degradation, redaction.

Everything here is offline. The OpenAI provider is driven through an injected
stub that mimics ``client.responses.create``, so no key and no network are
needed. The optional live check lives in ``test_openai_live_smoke.py``.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace

import httpx
import openai
import pytest
from sqlalchemy import select

from app.core.config import Settings, settings
from app.core.redaction import redact
from app.db.models.audit import LLMUsageRecord
from app.llm.base import LLMConfigurationError, LLMError, Message, parse_json_object
from app.llm.client import (
    PRICING_LAST_VERIFIED,
    PRICING_SOURCE_URL,
    PRICING_STATUS_PRICED,
    PRICING_STATUS_UNPRICED,
    PRICING_STATUS_USAGE_UNKNOWN,
    PRICING_STATUS_ZERO_USAGE,
    LLMClient,
    build_user_prompt,
    estimate_cost,
    is_model_priced,
    normalize_model_name,
    persisted_usage_status,
    price_per_million,
    rollup_pricing_status,
    status_cost_complete,
    usage_pricing_status,
)
from app.llm.factory import get_provider, provider_status, reset_provider_cache
from app.llm.mock import MockProvider
from app.llm.openai_provider import OpenAIProvider
from tests.conftest import auth_header, login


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


# --------------------------------------------------------------------------- stubs


class _FakeUsage:
    def __init__(self, input_tokens: int = 120, output_tokens: int = 30) -> None:
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.total_tokens = input_tokens + output_tokens


_DEFAULT_USAGE: object = object()


class _FakeResponse:
    def __init__(
        self,
        text: str = '{"ok": true}',
        *,
        status: str = "completed",
        model: str = "gpt-4.1-mini",
        usage: _FakeUsage | None | object = _DEFAULT_USAGE,
        error: object | None = None,
        incomplete_reason: str | None = None,
    ) -> None:
        self.output_text = text
        self.status = status
        self.model = model
        # ``usage=None`` models a provider response with no usage metadata;
        # omitting it keeps the default reported usage for older tests.
        self.usage = _FakeUsage() if usage is _DEFAULT_USAGE else usage
        self.id = f"resp_{uuid.uuid4().hex[:12]}"
        self.error = error
        self.incomplete_details = (
            SimpleNamespace(reason=incomplete_reason) if incomplete_reason else None
        )


class _StubResponses:
    """Replays a script: exceptions are raised, responses are returned."""

    def __init__(self, *steps: object) -> None:
        self._steps = list(steps) or [_FakeResponse()]
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        step = self._steps[min(len(self.calls) - 1, len(self._steps) - 1)]
        if isinstance(step, BaseException):
            raise step
        return step


class _StubClient:
    def __init__(self, *steps: object) -> None:
        self.responses = _StubResponses(*steps)


def _request() -> httpx.Request:
    return httpx.Request("POST", "https://api.openai.com/v1/responses")


def _status_error(cls, status: int, message: str):
    response = httpx.Response(status, request=_request(), json={"error": {"message": message}})
    return cls(message, response=response, body={"error": {"message": message}})


def _provider(*steps: object, **kwargs) -> tuple[OpenAIProvider, _StubClient]:
    stub = _StubClient(*steps)
    options = {
        "model": "gpt-4.1-mini",
        "api_key": "sk-test-key-value-not-real",
        "timeout": 5,
        "max_retries": 2,
        "max_output_tokens": 1200,
    }
    options.update(kwargs)
    return OpenAIProvider(sdk_client=stub, **options), stub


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


# --------------------------------------------------------------------- mock path


def test_mock_provider_still_replays_the_deterministic_payload():
    provider = MockProvider(model="offline-simulation", max_retries=0)

    response = provider.complete(
        [Message(role="user", content="hello")],
        mock_payload={"root_cause": "pool exhaustion", "confidence": 0.7},
    )

    payload = json.loads(response.text)
    assert payload["root_cause"] == "pool exhaustion"
    assert response.provider == "mock"
    assert response.prompt_tokens > 0
    assert response.raw == {"simulated": True}


def test_provider_selection_defaults_to_mock_without_credentials(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "mock")
    reset_provider_cache()

    provider = get_provider()
    status = provider_status()

    assert isinstance(provider, MockProvider)
    assert status["provider"] == "mock"
    assert status["live"] is False
    assert status["configured"] is True
    assert status["requires_api_key"] is False


# ------------------------------------------------------------------- openai path


def test_openai_provider_initialization_uses_sdk_client_without_retries():
    provider = OpenAIProvider(model="gpt-4.1-mini", api_key="sk-test-key-value", timeout=12)

    client = provider._ensure_client()

    assert isinstance(client, openai.OpenAI)
    # The base class owns retries; SDK retries must stay disabled.
    assert client.max_retries == 0
    assert provider.name == "openai"
    assert provider.model == "gpt-4.1-mini"


def test_openai_missing_api_key_raises_configuration_error():
    provider = OpenAIProvider(model="gpt-4.1-mini", api_key=None, max_retries=2)

    with pytest.raises(LLMConfigurationError, match="OPENAI_API_KEY"):
        provider.complete(_messages())


def test_openai_invalid_key_is_configuration_error_and_not_retried():
    provider, stub = _provider(
        _status_error(openai.AuthenticationError, 401, "Incorrect API key provided"),
        max_retries=2,
    )

    with pytest.raises(LLMConfigurationError, match="401"):
        provider.complete(_messages())

    # Configuration errors must never be retried.
    assert len(stub.responses.calls) == 1


def test_openai_successful_response_is_mapped_to_the_contract():
    fake = _FakeResponse(
        text='{"root_cause": "connection pool exhaustion", "confidence": 0.8}',
        usage=_FakeUsage(input_tokens=800, output_tokens=120),
    )
    provider, stub = _provider(fake)

    response = provider.complete(_messages(), temperature=0.1, max_tokens=300)

    call = stub.responses.calls[0]
    assert call["model"] == "gpt-4.1-mini"
    assert call["instructions"] == "system guardrails"
    assert call["input"] == [{"role": "user", "content": "analyse the incident"}]
    assert call["text"] == {"format": {"type": "json_object"}}
    assert call["store"] is False
    assert call["max_output_tokens"] == 300
    assert call["temperature"] == 0.1

    assert "connection pool exhaustion" in response.text
    assert response.provider == "openai"
    assert response.prompt_tokens == 800
    assert response.completion_tokens == 120
    assert response.total_tokens == 920
    assert response.raw["status"] == "completed"
    assert "sk-test" not in json.dumps(response.raw)


def test_openai_output_tokens_are_capped_by_configuration():
    provider, stub = _provider(_FakeResponse(), max_output_tokens=1200)

    provider.complete(_messages(), max_tokens=50_000)

    assert stub.responses.calls[0]["max_output_tokens"] == 1200


def test_openai_rate_limit_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setattr("app.llm.base.time.sleep", lambda *_: None)
    provider, stub = _provider(_status_error(openai.RateLimitError, 429, "rate limited"), _FakeResponse())

    response = provider.complete(_messages())

    assert response.text
    assert len(stub.responses.calls) == 2


def test_openai_rate_limit_exhausts_retries(monkeypatch):
    monkeypatch.setattr("app.llm.base.time.sleep", lambda *_: None)
    provider, stub = _provider(_status_error(openai.RateLimitError, 429, "rate limited"), max_retries=1)

    with pytest.raises(LLMError, match="rate limit"):
        provider.complete(_messages())

    assert len(stub.responses.calls) == 2


def test_openai_timeout_raises_llm_error():
    provider, _ = _provider(openai.APITimeoutError(request=_request()), max_retries=0)

    with pytest.raises(LLMError, match="timed out"):
        provider.complete(_messages())


def test_openai_network_failure_raises_llm_error():
    provider, _ = _provider(openai.APIConnectionError(request=_request()), max_retries=0)

    with pytest.raises(LLMError, match="Could not reach"):
        provider.complete(_messages())


def test_openai_server_error_is_transient_and_retried(monkeypatch):
    monkeypatch.setattr("app.llm.base.time.sleep", lambda *_: None)
    provider, stub = _provider(_status_error(openai.InternalServerError, 503, "overloaded"), _FakeResponse())

    provider.complete(_messages())

    assert len(stub.responses.calls) == 2


def test_openai_unknown_model_is_a_configuration_error():
    provider, _ = _provider(_status_error(openai.NotFoundError, 404, "model not found"), max_retries=2)

    with pytest.raises(LLMConfigurationError, match="configuration"):
        provider.complete(_messages())


def test_openai_empty_and_incomplete_outputs_are_errors():
    empty, _ = _provider(_FakeResponse(text="  ", status="completed"))
    with pytest.raises(LLMError, match="no text"):
        empty.complete(_messages())

    incomplete, _ = _provider(
        _FakeResponse(text="", status="incomplete", incomplete_reason="max_output_tokens")
    )
    with pytest.raises(LLMError, match="max_output_tokens"):
        incomplete.complete(_messages())


def test_malformed_model_output_is_rejected_by_the_parser():
    provider, _ = _provider(_FakeResponse(text="this is not json at all"), max_retries=0)

    response = provider.complete(_messages())

    with pytest.raises(LLMError, match="JSON"):
        parse_json_object(response.text)


# ------------------------------------------------------- structured call + usage


def test_structured_call_validates_json_and_records_usage(db):
    fake = _FakeResponse(
        text='{"root_cause": "pool exhaustion", "confidence": 0.8}',
        usage=_FakeUsage(input_tokens=400, output_tokens=60),
    )
    provider, _ = _provider(fake)
    client = LLMClient(db, organization_id=None, agent_name="root_cause", provider=provider)

    parsed = client.structured(task="unit-test", user="analyse", mock_payload={"fallback": True})

    assert parsed["root_cause"] == "pool exhaustion"
    assert parsed["confidence"] == 0.8

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.provider == "openai"
    assert record.model == "gpt-4.1-mini"
    assert record.operation == "unit-test"
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (400, 60, 460)
    assert record.success is True
    assert record.estimated_cost_usd == estimate_cost("gpt-4.1-mini", 400, 60)
    assert record.estimated_cost_usd > 0
    assert record.usage_status == PRICING_STATUS_PRICED


def test_failed_call_is_recorded_without_leaking_the_key(db):
    provider, _ = _provider(
        _status_error(openai.AuthenticationError, 401, "Incorrect API key provided"),
        api_key="sk-super-secret-value",
        max_retries=0,
    )
    client = LLMClient(db, organization_id=None, provider=provider)

    with pytest.raises(LLMConfigurationError) as excinfo:
        client.structured(task="unit-test", user="analyse", mock_payload={})

    assert "sk-super-secret-value" not in str(excinfo.value)
    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert record.error_message
    assert "sk-super-secret-value" not in record.error_message


def test_estimate_cost_knows_openai_and_refuses_to_guess():
    assert estimate_cost("gpt-4.1-mini", 1_000_000, 0) == 0.4
    assert estimate_cost("gpt-4.1-mini", 0, 1_000_000) == 1.6
    assert estimate_cost("unlisted-model", 1_000_000, 1_000_000) is None


def test_estimate_cost_uses_official_dated_gemini_pricing():
    assert PRICING_SOURCE_URL == "https://ai.google.dev/gemini-api/docs/pricing"
    assert PRICING_LAST_VERIFIED == date(2026, 12, 15)
    assert price_per_million("gemini-3.8-flash", at=date(2026, 12, 15)) == (0.75, 3.75)
    assert price_per_million("gemini-3.8-flash", at=date(2027, 1, 1)) == (1.50, 7.50)
    assert estimate_cost("gemini-3.8-flash", 1_000_000, 0, at=date(2026, 12, 31)) == 0.75
    assert estimate_cost("gemini-3.8-flash", 0, 1_000_000, at=date(2026, 12, 31)) == 3.75
    assert estimate_cost("gemini-3.8-flash", 1_000_000, 1_000_000, at=date(2027, 1, 1)) == 9.0
    # UTC date decides the applicable tier for aware datetimes.
    before = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
    after = datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
    assert estimate_cost("gemini-3.8-flash", 0, 1_000_000, at=before) == 3.75
    assert estimate_cost("gemini-3.8-flash", 0, 1_000_000, at=after) == 7.5


def test_model_name_aliases_and_unpriced_variants_are_handled_explicitly():
    assert normalize_model_name(" models/gemini-3.8-flash ") == "gemini-3.8-flash"
    assert is_model_priced("models/gemini-3.8-flash") is True
    assert is_model_priced("gemini-3.8-flash") is True
    # Snapshot/version suffixes and case changes are not guessed.
    assert is_model_priced("gemini-3.8-flash-001") is False
    assert is_model_priced("gemini-3.8-flash-preview") is False
    assert is_model_priced("GEMINI-3.8-FLASH") is False
    assert estimate_cost("gemini-3.8-flash-001", 1_000_000, 0) is None
    # The offline mock is explicitly zero-priced, not unpriced.
    assert is_model_priced("offline-simulation") is True
    assert estimate_cost("offline-simulation", 1000, 100) == 0.0
    assert usage_pricing_status("offline-simulation", 1000, 100) == PRICING_STATUS_PRICED


def test_usage_pricing_status_distinguishes_zero_usage_and_unknown_models():
    assert usage_pricing_status("unlisted-model", 0, 0) == PRICING_STATUS_ZERO_USAGE
    assert usage_pricing_status("gemini-3.8-flash", 0, 0) == PRICING_STATUS_ZERO_USAGE
    assert usage_pricing_status("unlisted-model", 100, 20) == PRICING_STATUS_UNPRICED
    assert usage_pricing_status("gemini-3.8-flash", 100, 20) == PRICING_STATUS_PRICED
    # A call whose provider never returned usage metadata is unknown, even
    # when the numeric token fields are zero.
    assert usage_pricing_status("gemini-3.8-flash", 0, 0, usage_reported=False) == (
        PRICING_STATUS_USAGE_UNKNOWN
    )
    assert usage_pricing_status("unlisted-model", 100, 20, usage_reported=False) == (
        PRICING_STATUS_USAGE_UNKNOWN
    )


def test_persisted_status_handles_legacy_rows_and_rollups():
    # Legacy rows predate persisted status: nonzero tokens are classifiable,
    # zero-token legacy rows are unknown rather than confirmed zero.
    assert persisted_usage_status("gemini-3.8-flash", 10, 0, None) == PRICING_STATUS_PRICED
    assert persisted_usage_status("unlisted-model", 10, 0, None) == PRICING_STATUS_UNPRICED
    assert persisted_usage_status("gemini-3.8-flash", 0, 0, None) == PRICING_STATUS_USAGE_UNKNOWN
    assert persisted_usage_status("gemini-3.8-flash", 0, 0, "zero_usage") == (
        PRICING_STATUS_ZERO_USAGE
    )
    assert persisted_usage_status("gemini-3.8-flash", 0, 0, "not-a-status") == (
        PRICING_STATUS_USAGE_UNKNOWN
    )
    # Conservative precedence: unknown > unpriced > priced > zero.
    assert rollup_pricing_status(
        {"priced": 2, "unpriced": 1, "zero_usage": 1, "usage_unknown": 0}
    ) == PRICING_STATUS_UNPRICED
    assert rollup_pricing_status(
        {"priced": 2, "unpriced": 0, "zero_usage": 1, "usage_unknown": 1}
    ) == PRICING_STATUS_USAGE_UNKNOWN
    assert rollup_pricing_status(
        {"priced": 1, "unpriced": 0, "zero_usage": 1, "usage_unknown": 0}
    ) == PRICING_STATUS_PRICED
    assert rollup_pricing_status(
        {"priced": 0, "unpriced": 0, "zero_usage": 1, "usage_unknown": 0}
    ) == PRICING_STATUS_ZERO_USAGE
    assert status_cost_complete(
        {"priced": 1, "unpriced": 0, "zero_usage": 1, "usage_unknown": 0}
    ) is True
    assert status_cost_complete(
        {"priced": 1, "unpriced": 1, "zero_usage": 0, "usage_unknown": 0}
    ) is False
    assert status_cost_complete(
        {"priced": 1, "unpriced": 0, "zero_usage": 0, "usage_unknown": 1}
    ) is False


def test_unknown_model_usage_is_recorded_as_unpriced_not_free(db):
    fake = _FakeResponse(
        text='{"root_cause": "pool exhaustion", "confidence": 0.8}',
        usage=_FakeUsage(input_tokens=1000, output_tokens=100),
    )
    provider, _ = _provider(fake, model="unlisted-model")
    client = LLMClient(db, organization_id=None, agent_name="root_cause", provider=provider)

    client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.model == "unlisted-model"
    assert record.total_tokens == 1100
    # Numeric column stays backward-compatible (0.0) while status is explicit.
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_UNPRICED
    assert estimate_cost(record.model, record.prompt_tokens, record.completion_tokens) is None
    assert usage_pricing_status(
        record.model, record.prompt_tokens, record.completion_tokens
    ) == PRICING_STATUS_UNPRICED


def test_failed_json_parse_retains_reported_usage_and_cost(db):
    fake = _FakeResponse(text="this is not json", usage=_FakeUsage(input_tokens=400, output_tokens=60))
    provider, _ = _provider(fake, max_retries=0)
    client = LLMClient(db, organization_id=None, agent_name="root_cause", provider=provider)

    with pytest.raises(LLMError, match="JSON"):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (400, 60, 460)
    assert record.estimated_cost_usd == estimate_cost("gpt-4.1-mini", 400, 60)
    assert record.estimated_cost_usd is not None and record.estimated_cost_usd > 0
    assert record.usage_status == PRICING_STATUS_PRICED
    assert usage_pricing_status(record.model, record.prompt_tokens, record.completion_tokens) == (
        PRICING_STATUS_PRICED
    )


def test_explicit_zero_token_response_records_zero_usage(db):
    fake = _FakeResponse(usage=_FakeUsage(input_tokens=0, output_tokens=0))
    provider, _ = _provider(fake)
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=provider)

    client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (0, 0, 0)
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_ZERO_USAGE
    assert persisted_usage_status(
        record.model, record.prompt_tokens, record.completion_tokens, record.usage_status
    ) == PRICING_STATUS_ZERO_USAGE


def test_missing_usage_metadata_on_success_is_usage_unknown_not_zero(db):
    fake = _FakeResponse(usage=None)
    provider, _ = _provider(fake)
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=provider)

    client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is True
    assert record.total_tokens == 0
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_USAGE_UNKNOWN


def test_timeout_failure_records_usage_unknown_not_zero_usage(db):
    provider, _ = _provider(openai.APITimeoutError(request=_request()), max_retries=0)
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=provider)

    with pytest.raises(LLMError, match="timed out"):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert "timed out" in (record.error_message or "")
    assert record.total_tokens == 0
    # Numeric cost stays 0.0 for backward compatibility, but the persisted
    # status proves it is unknown usage rather than a confirmed zero.
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_USAGE_UNKNOWN
    assert persisted_usage_status(
        record.model, record.prompt_tokens, record.completion_tokens, record.usage_status
    ) == PRICING_STATUS_USAGE_UNKNOWN


def test_network_failure_records_usage_unknown_not_zero_usage(db):
    provider, _ = _provider(openai.APIConnectionError(request=_request()), max_retries=0)
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=provider)

    with pytest.raises(LLMError, match="Could not reach"):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert record.total_tokens == 0
    assert record.estimated_cost_usd == 0.0
    assert record.usage_status == PRICING_STATUS_USAGE_UNKNOWN


def test_failed_response_with_usage_metadata_preserves_priced_usage(db):
    failed = _FakeResponse(
        text="",
        status="incomplete",
        incomplete_reason="max_output_tokens",
        usage=_FakeUsage(input_tokens=300, output_tokens=40),
    )
    provider, _ = _provider(failed, max_retries=0)
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=provider)

    with pytest.raises(LLMError, match="max_output_tokens"):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (300, 40, 340)
    assert record.estimated_cost_usd == estimate_cost("gpt-4.1-mini", 300, 40)
    assert record.usage_status == PRICING_STATUS_PRICED


def test_retry_accumulates_usage_from_failed_responses(monkeypatch, db):
    monkeypatch.setattr("app.llm.base.time.sleep", lambda *_: None)
    failed = _FakeResponse(
        text="",
        status="incomplete",
        incomplete_reason="max_output_tokens",
        usage=_FakeUsage(input_tokens=300, output_tokens=40),
    )
    provider, stub = _provider(failed, max_retries=1)
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=provider)

    with pytest.raises(LLMError):
        client.structured(task="unit-test", user="analyse", mock_payload={})

    assert len(stub.responses.calls) == 2
    record = db.execute(select(LLMUsageRecord)).scalars().one()
    assert record.success is False
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (600, 80, 680)
    assert record.estimated_cost_usd == estimate_cost("gpt-4.1-mini", 600, 80)
    assert record.usage_status == PRICING_STATUS_PRICED


def test_multiple_calls_with_mixed_accounting_states(db):
    provider, _ = _provider(
        _FakeResponse(usage=_FakeUsage(input_tokens=100, output_tokens=10)),
        _FakeResponse(usage=_FakeUsage(input_tokens=0, output_tokens=0)),
        _FakeResponse(usage=_FakeUsage(input_tokens=50, output_tokens=5)),
        openai.APITimeoutError(request=_request()),
        max_retries=0,
    )
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=provider)

    client.structured(task="priced", user="analyse", mock_payload={})
    client.structured(task="zero", user="analyse", mock_payload={})
    provider.model = "unlisted-model"
    client.structured(task="unpriced", user="analyse", mock_payload={})
    with pytest.raises(LLMError, match="timed out"):
        client.structured(task="unknown", user="analyse", mock_payload={})

    records = {record.operation: record for record in db.execute(select(LLMUsageRecord)).scalars()}
    assert records["priced"].usage_status == PRICING_STATUS_PRICED
    assert records["zero"].usage_status == PRICING_STATUS_ZERO_USAGE
    assert records["unpriced"].usage_status == PRICING_STATUS_UNPRICED
    assert records["unpriced"].estimated_cost_usd == 0.0
    assert records["unknown"].usage_status == PRICING_STATUS_USAGE_UNKNOWN
    assert records["unknown"].estimated_cost_usd == 0.0
    counts = {"priced": 0, "unpriced": 0, "zero_usage": 0, "usage_unknown": 0}
    for record in records.values():
        counts[record.usage_status] += 1
    assert counts == {"priced": 1, "unpriced": 1, "zero_usage": 1, "usage_unknown": 1}
    assert rollup_pricing_status(counts) == PRICING_STATUS_USAGE_UNKNOWN
    assert status_cost_complete(counts) is False


def test_usage_rows_remain_append_only_across_calls(db):
    provider, _ = _provider(
        _FakeResponse(usage=_FakeUsage(input_tokens=100, output_tokens=10)),
        _FakeResponse(usage=_FakeUsage(input_tokens=200, output_tokens=20)),
    )
    client = LLMClient(db, organization_id=None, agent_name="intake", provider=provider)

    client.structured(task="first", user="analyse", mock_payload={})
    client.structured(task="second", user="analyse", mock_payload={})

    records = list(db.execute(select(LLMUsageRecord)).scalars())
    assert len(records) == 2
    assert len({record.id for record in records}) == 2
    by_operation = {record.operation: record for record in records}
    assert by_operation["first"].total_tokens == 110
    assert by_operation["second"].total_tokens == 220
    assert by_operation["first"].estimated_cost_usd == estimate_cost("gpt-4.1-mini", 100, 10)
    assert by_operation["second"].estimated_cost_usd == estimate_cost("gpt-4.1-mini", 200, 20)


# ------------------------------------------------------------- agent degradation


class _FailingClient:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def structured(self, **_kwargs):
        raise self._error


def test_agent_degrades_to_deterministic_payload_on_runtime_error():
    ctx = SimpleNamespace(llm=_FailingClient(LLMError("provider unavailable")))

    payload, degraded = Agent().ask(
        ctx,
        instruction="analyse",
        sections=[("evidence", "real database rows")],
        mock_payload={"root_cause": "known from evidence"},
    )

    assert degraded is True
    assert payload == {"root_cause": "known from evidence"}


def test_agent_does_not_mask_configuration_errors():
    ctx = SimpleNamespace(llm=_FailingClient(LLMConfigurationError("OPENAI_API_KEY is not set")))

    with pytest.raises(LLMConfigurationError):
        Agent().ask(ctx, instruction="analyse", sections=[], mock_payload={"root_cause": "x"})


# --------------------------------------------------------------- status surface


def test_provider_status_reports_openai_without_exposing_the_key(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "sk-proj-supersecretvalue1234567890")
    monkeypatch.setattr(settings, "openai_model", "gpt-4.1-mini")
    reset_provider_cache()

    status = provider_status()

    assert status["provider"] == "openai"
    assert status["model"] == "gpt-4.1-mini"
    assert status["live"] is True
    assert status["configured"] is True
    assert status["requires_api_key"] is True
    assert status["max_output_tokens"] == settings.llm_max_output_tokens
    assert "supersecret" not in json.dumps(status)


def test_catalog_endpoint_reports_openai_selected_but_unconfigured(monkeypatch, client, demo_accounts):
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", None)
    reset_provider_cache()

    token = login(client, **demo_accounts["engineer"])["access_token"]
    response = client.get("/api/v1/code/capabilities", headers=auth_header(token))

    assert response.status_code == 200, response.text
    capabilities = response.json()
    assert capabilities["ai_provider"] == "openai"
    assert capabilities["ai_investigation"] is False
    # The capabilities payload reports flags and notes, never the secret itself.
    assert set(capabilities) == {
        "sandbox_execution",
        "sandbox_reason",
        "demo_scans",
        "github_configured",
        "github_missing_settings",
        "ai_investigation",
        "ai_provider",
        "ai_note",
        "pull_requests",
        "pull_request_reason",
        "artifact_storage",
        "website_scanning",
        "website_scanning_note",
    }
    assert "sk-" not in response.text.lower()


# ------------------------------------------------------------- configuration guard


def test_production_refuses_to_boot_with_openai_and_no_key():
    configuration = Settings(
        app_env="production",
        debug=False,
        secret_key="p" * 40,
        database_url="postgresql+psycopg://user:pass@db:5432/agentops",
        llm_provider="openai",
        openai_api_key=None,
    )

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        configuration.validate_runtime()


def test_production_accepts_openai_with_a_key():
    configuration = Settings(
        app_env="production",
        debug=False,
        secret_key="p" * 40,
        database_url="postgresql+psycopg://user:pass@db:5432/agentops",
        llm_provider="openai",
        openai_api_key="sk-test-only",
    )

    configuration.validate_runtime()


def test_development_keeps_mock_mode_working_without_any_key():
    configuration = Settings(app_env="development", llm_provider="mock", openai_api_key=None)

    configuration.validate_runtime()


# -------------------------------------------------------------------- redaction


def test_openai_keys_are_redacted_before_they_reach_storage_or_prompts():
    result = redact(
        "export OPENAI_API_KEY=sk-proj-abcdefghijklmnopqrstuvwx1234567890 "
        "legacy sk-abcdefghijklmnopqrstuvwxyz0123456789"
    )

    assert "sk-proj" not in result.text
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in result.text
    assert result.counts.get("openai_key") == 2
    assert "[REDACTED:openai_key]" in result.text


def test_redaction_ignores_short_hyphenated_words():
    text = "class=sk-button cursor=pointer"

    assert redact(text).text == text
