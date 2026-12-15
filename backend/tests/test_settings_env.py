"""Settings loaded the way Docker Compose supplies them.

Docker Compose hands every value to the container as a string. pydantic-settings
JSON-decodes list-typed fields (``cors_origins``, ``health_check_allowlist``)
*before* field validators run, so those values must be JSON arrays. A bare URL
or a comma separated list aborts startup with::

    SettingsError: error parsing value for field "cors_origins"

These tests pin both halves of that contract: the formats the backend accepts,
and the defaults docker-compose.yml actually ships.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError
from pydantic_settings.exceptions import SettingsError

from app.core.config import Settings

COMPOSE_FILE = Path(__file__).resolve().parents[2] / "docker-compose.yml"

DEFAULT_CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
DEFAULT_ALLOWLIST = ["localhost", "127.0.0.1"]

LIST_FIELDS = ("CORS_ORIGINS", "HEALTH_CHECK_ALLOWLIST")

# The root template is for Docker Compose; the backend one is for local dev.
ENV_TEMPLATES = (
    Path(__file__).resolve().parents[2] / ".env.example",
    Path(__file__).resolve().parents[1] / ".env.example",
)


def compose_default(key: str) -> str | None:
    """Return the ``${KEY:-default}`` fallback declared for ``key``, if any.

    The Compose file lives outside the backend build context, so this helper
    returns ``None`` when the repository root is not available.
    """
    if not COMPOSE_FILE.is_file():
        return None
    match = re.search(
        rf"^\s*{key}:\s*'?\$\{{{key}:-(\[.*\])}}'?\s*$",
        COMPOSE_FILE.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    return match.group(1) if match else None


def test_json_array_env_values_load(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8080"]')
    monkeypatch.setenv("HEALTH_CHECK_ALLOWLIST", '["localhost","127.0.0.1"]')

    settings = Settings(_env_file=None)

    assert settings.cors_origins == ["http://localhost:8080"]
    assert settings.health_check_allowlist == ["localhost", "127.0.0.1"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("CORS_ORIGINS", "http://localhost:8080"),
        ("CORS_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080"),
        ("HEALTH_CHECK_ALLOWLIST", "localhost,127.0.0.1"),
    ],
)
def test_non_json_env_value_is_rejected(
    monkeypatch: pytest.MonkeyPatch, field: str, value: str
) -> None:
    """A bare URL or CSV is a startup failure, not a silently empty allow-list."""
    monkeypatch.setenv(field, value)

    with pytest.raises((SettingsError, ValidationError)) as excinfo:
        Settings(_env_file=None)

    assert field.lower() in str(excinfo.value)


def test_frontend_origin_is_a_plain_string(monkeypatch: pytest.MonkeyPatch) -> None:
    """frontend_origin feeds redirect URLs, so it must not be JSON encoded."""
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:8080")

    settings = Settings(_env_file=None)

    assert settings.frontend_origin == "http://localhost:8080"


def test_programmatic_csv_is_still_split() -> None:
    """Existing in-code construction keeps accepting a comma separated string."""
    settings = Settings(_env_file=None, cors_origins="http://a.test,http://b.test")

    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_defaults_unchanged_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (*LIST_FIELDS, "FRONTEND_ORIGIN"):
        monkeypatch.delenv(key, raising=False)

    settings = Settings(_env_file=None)

    assert settings.cors_origins == DEFAULT_CORS_ORIGINS
    assert settings.health_check_allowlist == DEFAULT_ALLOWLIST


@pytest.mark.parametrize("field", LIST_FIELDS)
def test_compose_default_is_a_json_array(field: str) -> None:
    """Guard the Compose default so a bare URL cannot be reintroduced."""
    default = compose_default(field)
    if default is None:
        pytest.skip(f"{field} has no literal default in {COMPOSE_FILE}")

    assert isinstance(json.loads(default), list), default


@pytest.mark.parametrize(
    "template", ENV_TEMPLATES, ids=lambda path: f"{path.parent.name}/{path.name}"
)
def test_env_templates_use_json_arrays(template: Path) -> None:
    """Copying a template to .env must not reproduce the startup failure."""
    if not template.is_file():
        pytest.skip(f"{template} is not present")

    values: dict[str, str] = {}
    for raw in template.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()

    for field in LIST_FIELDS:
        if field in values:
            parsed = json.loads(values[field])
            assert isinstance(parsed, list), f"{template}: {field}={values[field]}"
