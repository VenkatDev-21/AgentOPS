"""Health and error-envelope tests."""

from __future__ import annotations

from app.core.config import settings


def test_root_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "AgentOps Intelligence"


def test_readiness_reports_database(client):
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["components"]["database"]["status"] == "ok"
    assert body["components"]["llm"]["status"] == "ok"


def test_readiness_flags_openai_without_a_key(client, monkeypatch):
    # LLM_API_KEY does not belong to the OpenAI provider; readiness must look
    # at OPENAI_API_KEY instead of reporting a false degradation.
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", None)

    body = client.get("/api/v1/health/ready").json()

    assert body["components"]["llm"]["status"] == "degraded"
    assert "OPENAI_API_KEY" in body["components"]["llm"]["detail"]
    assert "sk-" not in str(body)


def test_readiness_accepts_openai_with_its_own_key(client, monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test-only-not-real")
    monkeypatch.setattr(settings, "openai_model", "gpt-4.1-mini")

    body = client.get("/api/v1/health/ready").json()

    assert body["components"]["llm"]["status"] == "ok"
    assert "gpt-4.1-mini" in body["components"]["llm"]["detail"]
    assert "sk-test-only-not-real" not in str(body)


def test_readiness_flags_gemini_without_a_key(client, monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_api_key", None)

    body = client.get("/api/v1/health/ready").json()

    assert body["components"]["llm"]["status"] == "degraded"
    assert "LLM_API_KEY" in body["components"]["llm"]["detail"]
    assert "AIza" not in str(body)


def test_readiness_accepts_gemini_with_its_key(client, monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_api_key", "AIza" + "A" * 35)
    monkeypatch.setattr(settings, "llm_model", "gemini-3.8-flash")

    body = client.get("/api/v1/health/ready").json()

    assert body["components"]["llm"]["status"] == "ok"
    assert "gemini-3.8-flash" in body["components"]["llm"]["detail"]
    assert "AIza" not in str(body)


def test_readiness_treats_keyless_ollama_as_ok(client, monkeypatch):
    # Ollama is a local server: an empty LLM_API_KEY is not a degradation.
    monkeypatch.setattr(settings, "llm_provider", "ollama")
    monkeypatch.setattr(settings, "llm_api_key", None)

    body = client.get("/api/v1/health/ready").json()

    assert body["components"]["llm"]["status"] == "ok"
    assert "ollama" in body["components"]["llm"]["detail"]


def test_request_id_header_is_echoed(client):
    response = client.get("/health", headers={"X-Request-ID": "abc123"})
    assert response.headers["X-Request-ID"] == "abc123"


def test_unknown_route_uses_error_envelope(client):
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "not_found"
    assert "request_id" in body["error"]
