"""GitHub App private-key handling.

Deployment platforms store PEM keys in different shapes (multiline, escaped
newlines, quoted JSON strings, collapsed single lines). These tests verify that
all supported shapes produce a valid RS256 App JWT and that malformed values
fail as configuration errors rather than unhandled 500 responses.
"""

from __future__ import annotations

import json

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import settings
from app.core.github_private_key import (
    is_valid_github_private_key,
    normalize_github_private_key,
)
from app.services.github_service import GithubAppClient, GithubNotConfigured
from tests.conftest import auth_header, login


@pytest.fixture(scope="module")
def rsa_key_pair() -> tuple[str, str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pkcs8 = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    rsa_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return pkcs8, rsa_pem, public


@pytest.mark.parametrize(
    "transform",
    [
        lambda value: value,
        lambda value: value.replace("\n", "\\n"),
        lambda value: json.dumps(value),
        lambda value: value.replace("\n", "\r\n"),
        lambda value: value.replace("\n", "\\\\n"),
        lambda value: " ".join(value.splitlines()),
        lambda value: f"  {value}  ",
    ],
    ids=[
        "multiline",
        "escaped-newlines",
        "quoted-json",
        "crlf",
        "double-escaped-newlines",
        "collapsed-single-line",
        "surrounding-whitespace",
    ],
)
def test_private_key_variants_sign_valid_app_jwt(rsa_key_pair, transform):
    pkcs8, rsa_pem, public = rsa_key_pair
    for raw in (pkcs8, rsa_pem):
        value = transform(raw)
        assert is_valid_github_private_key(value)
        assert "BEGIN" in normalize_github_private_key(value)
        token = GithubAppClient(app_id="123", private_key=value).app_jwt()
        claims = jwt.decode(token, public, algorithms=["RS256"])
        assert claims["iss"] == "123"


def test_public_and_malformed_keys_are_configuration_errors(rsa_key_pair):
    pkcs8, _, public = rsa_key_pair
    truncated = pkcs8.rsplit("-----END", 1)[0]
    for bad in ("not-a-key", public, truncated):
        assert not is_valid_github_private_key(bad)
        with pytest.raises(GithubNotConfigured) as exc:
            GithubAppClient(app_id="123", private_key=bad).app_jwt()
        message = str(exc.value)
        assert "GITHUB_APP_PRIVATE_KEY" in message
        assert public.strip() not in message
        assert "BEGIN" not in message


def test_invalid_private_key_is_reported_and_never_returns_500(
    client, demo_accounts, monkeypatch
):
    monkeypatch.setattr(settings, "github_app_id", "123", raising=False)
    monkeypatch.setattr(settings, "github_app_slug", "agentops-intelligence", raising=False)
    monkeypatch.setattr(settings, "github_webhook_secret", "whsec", raising=False)
    monkeypatch.setattr(settings, "github_app_private_key", "not-a-private-key", raising=False)

    assert settings.github_configured is False
    assert "GITHUB_APP_PRIVATE_KEY" in settings.github_missing_settings

    admin = login(client, **demo_accounts["admin"])
    headers = auth_header(admin["access_token"])

    status = client.get("/api/v1/code/github/status", headers=headers)
    assert status.status_code == 200, status.text
    payload = status.json()
    assert payload["configured"] is False
    assert "GITHUB_APP_PRIVATE_KEY" in payload["missing_settings"]
    assert "GITHUB_APP_PRIVATE_KEY" in payload["note"]
    assert payload["install_url"] is None

    response = client.post(
        "/api/v1/code/github/installations",
        json={"installation_id": 123},
        headers=headers,
    )
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "service_unavailable"
    assert "GITHUB_APP_PRIVATE_KEY" in response.json()["error"]["details"]["missing"]
