"""Optional live OpenAI smoke test.

The normal suite never runs this: it requires an explicit opt-in **and** a real
key, so CI and local runs stay offline and free.

    $env:RUN_OPENAI_LIVE_TEST = "1"
    $env:OPENAI_API_KEY = "sk-..."
    $env:OPENAI_MODEL = "gpt-4.1-mini"   # optional
    python -m pytest tests/test_openai_live_smoke.py -v

Nothing here prints or asserts on the key itself.
"""

from __future__ import annotations

import os

import pytest

from app.llm.base import Message
from app.llm.openai_provider import OpenAIProvider

_ENABLED = os.getenv("RUN_OPENAI_LIVE_TEST") == "1" and bool(os.getenv("OPENAI_API_KEY"))

pytestmark = pytest.mark.skipif(
    not _ENABLED,
    reason="set RUN_OPENAI_LIVE_TEST=1 and OPENAI_API_KEY to call the real API",
)


def test_live_openai_responses_roundtrip() -> None:
    provider = OpenAIProvider(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        api_key=os.getenv("OPENAI_API_KEY"),
        timeout=45,
        max_retries=0,
        max_output_tokens=64,
    )

    response = provider.complete(
        [
            Message(role="system", content='Reply with the JSON object {"ok": true} only.'),
            Message(role="user", content="Return the JSON object now."),
        ],
        json_mode=True,
    )

    assert response.text.strip()
    assert response.provider == "openai"
    assert response.model
    assert response.prompt_tokens > 0
    assert response.completion_tokens > 0
