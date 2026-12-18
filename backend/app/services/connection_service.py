"""Guided connection helpers: SSRF-safe website validation and GitHub tests."""

from __future__ import annotations

from urllib.parse import urlsplit

from app.core.config import settings
from app.core.errors import UnprocessableError
from app.schemas.code_intelligence import WebsiteTestRequest, WebsiteTestResponse
from app.services.website_audit import normalize_website_url

_WEBSITE_LIMITATIONS: tuple[str, ...] = (
    "Only public http(s) URLs are accepted; literal private, loopback, link-local or reserved IP "
    "addresses are rejected unless the host is explicitly allow-listed.",
    "The API validates the URL only; reachability, DNS, TLS and headers are probed later by the "
    "scan worker during an authorized website audit. No outbound request is made here.",
    "Bounded probes target the authorized URL and same-host discovered links/assets only. "
    "Authenticated pages, browser console errors and unrestricted crawling are not supported.",
    "A website audit requires explicit authorization confirmation and a registered website URL.",
)

_FAILED_NOTE = (
    "The URL did not pass SSRF-safe validation. No outbound request was made. "
    "Only public http(s) URLs can be scanned."
)


def website_limitations() -> list[str]:
    return list(_WEBSITE_LIMITATIONS)


def test_website(payload: WebsiteTestRequest) -> WebsiteTestResponse:
    """Validate a website URL without touching the network.

    This mirrors the validation applied when a website URL is saved so the UI
    can show eligibility and limitations before a scan is queued. Actual
    reachability is verified by the scan worker at scan time.
    """
    try:
        normalized = normalize_website_url(payload.url, settings.website_scan_allowed_hosts)
    except UnprocessableError as exc:
        return WebsiteTestResponse(
            valid=False,
            authorization_confirmed=bool(payload.authorized),
            connection_test="failed",
            reachability="not_probed",
            eligible_for_website_audit=False,
            limitations=website_limitations(),
            note=_FAILED_NOTE,
            error=exc.message,
        )
    host = urlsplit(normalized).hostname or ""
    authorized = bool(payload.authorized)
    if authorized:
        note = (
            "URL syntax and SSRF-safe validation passed and authorization is confirmed. "
            "Reachability, DNS, TLS and headers are verified by the scan worker during the "
            "authorized website audit; no outbound request was made by the API."
        )
    else:
        note = (
            "URL syntax and SSRF-safe validation passed, but authorization is not confirmed. "
            "Confirm you are authorized to scan this website before running a website audit."
        )
    return WebsiteTestResponse(
        valid=True,
        normalized_url=normalized,
        host=host,
        authorization_confirmed=authorized,
        connection_test="passed_validation",
        reachability="not_probed",
        eligible_for_website_audit=authorized,
        limitations=website_limitations(),
        note=note,
    )
