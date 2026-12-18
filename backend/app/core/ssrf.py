"""SSRF protection for outbound health checks.

Rules enforced before any outbound HTTP request:

1. Only ``http`` / ``https`` schemes.
2. No embedded credentials (``http://user:pass@host``).
3. The hostname must resolve, and every resolved address must be public — i.e.
   not loopback, private, link-local (cloud metadata), reserved, multicast or
   unspecified — **unless** the hostname is explicitly allow-listed in settings.
4. Redirects are never followed (httpx ``follow_redirects=False``), so a public
   URL cannot bounce the request into the internal network.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

from app.core.errors import UnprocessableError


def _is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_outbound_url(
    url: str, allowlist: list[str], *, label: str | None = None
) -> str:
    """Validate and normalise a URL, raising ``UnprocessableError`` if unsafe.

    ``label`` customises the user-facing wording (for example "Website scan");
    when omitted the original health-check wording is preserved verbatim.
    """
    candidate = (url or "").strip()
    prefix = label or "Health check"
    plural = prefix if label else "Health checks"
    if not candidate:
        raise UnprocessableError(f"A {prefix.lower() if label else 'health check'} URL is required.")

    parts = urlsplit(candidate)
    if parts.scheme not in {"http", "https"}:
        raise UnprocessableError(f"{prefix} URLs must use http or https.")
    if parts.username or parts.password:
        raise UnprocessableError(f"{prefix} URLs must not contain credentials.")
    host = parts.hostname
    if not host:
        raise UnprocessableError(f"{prefix} URL is missing a hostname.")
    if parts.port is not None and not (1 <= parts.port <= 65535):
        raise UnprocessableError(f"{prefix} URL has an invalid port.")

    normalised_host = host.lower().strip(".")
    host_allowlisted = normalised_host in {entry.lower() for entry in allowlist}

    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(normalised_host, None)}
    except socket.gaierror as exc:
        raise UnprocessableError(f"Hostname '{host}' could not be resolved.") from exc

    if not addresses:
        raise UnprocessableError(f"Hostname '{host}' did not resolve to an address.")

    if not host_allowlisted:
        for address in addresses:
            try:
                public = _is_public_ip(address)
            except ValueError as exc:
                raise UnprocessableError("Health check URL resolved to an invalid address.") from exc
            if not public:
                raise UnprocessableError(
                    f"{plural} may not target private, loopback or link-local addresses "
                    "unless the host is allow-listed."
                )

    # Strip fragment and trailing whitespace; keep the path/query intact.
    return parts._replace(fragment="").geturl()
