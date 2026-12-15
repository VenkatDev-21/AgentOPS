"""The edge proxy must not pass through a client-supplied client address.

``app.core.rate_limit.client_ip`` keys the login limiter (and audit rows) on
the *last* ``X-Forwarded-For`` hop -- the one the closest proxy appended -- so
a spoofed prefix cannot rotate the limiter identity. nginx's
``$proxy_add_x_forwarded_for`` *appends* to whatever the caller sent, which
would leave a caller-controlled hop in front; the proxy therefore overwrites
the header with its own peer address, leaving a single hop that both settings
agree on.

These tests read the config as text (nginx is not available in the test
environment) and skip when the repository checkout is not present.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

NGINX_CONF = Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf"


def _conf() -> str:
    if not NGINX_CONF.is_file():
        pytest.skip(f"{NGINX_CONF} is not present")
    # Comments explain why the append form is wrong; only directives count.
    return "\n".join(
        line for line in NGINX_CONF.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )


def test_forwarded_for_is_overwritten() -> None:
    conf = _conf()

    assert "proxy_set_header X-Forwarded-For $remote_addr;" in conf
    assert "$proxy_add_x_forwarded_for" not in conf


def test_real_ip_header_still_forwarded() -> None:
    """X-Real-IP stays available for logging without being trusted for limits."""
    assert "proxy_set_header X-Real-IP $remote_addr;" in _conf()


def test_api_proxy_timeout_covers_live_investigations() -> None:
    """A live LLM run takes minutes; a short proxy timeout 504s a finished run.

    POST /investigations executes the LangGraph workflow synchronously with one
    model call per agent, so the edge proxy's read timeout must exceed the
    backend's worst-case LLM budget instead of the old 120s value.
    """
    conf = _conf()

    read_timeout = re.search(r"proxy_read_timeout\s+(\d+)s;", conf)
    assert read_timeout, "proxy_read_timeout is not configured for /api/"
    assert int(read_timeout.group(1)) >= 600

    send_timeout = re.search(r"proxy_send_timeout\s+(\d+)s;", conf)
    assert send_timeout, "proxy_send_timeout is not configured for /api/"
    assert int(send_timeout.group(1)) >= 600
