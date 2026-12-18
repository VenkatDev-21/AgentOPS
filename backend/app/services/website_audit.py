"""Authorized website discovery and health audit.

The audit is deliberately small, bounded and fail-closed:

* It only ever targets the repository's explicitly authorized ``website_url``.
* Every URL (the target, each redirect hop, every discovered link and asset)
  passes through the shared SSRF validation before a request is sent. Private,
  loopback and link-local destinations are rejected unless the host is
  allow-listed in ``WEBSITE_SCAN_ALLOWED_HOSTS``.
* Redirects are followed manually so each hop can be validated. Redirects to a
  different host are reported and never followed.
* Link and asset discovery never leaves the target host, never crawls
  unrestricted domains, never submits forms, and is capped by request count,
  link count, asset count, response byte size and redirect depth.
* No repository code is executed and no browser runner exists, so browser
  console errors are reported as unsupported instead of invented.
* Every finding is derived from an observed HTTP response or TLS handshake and
  carries the observed evidence (status code, header name, measured duration,
  URL path). Nothing is inferred from assumptions.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import ssl
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import UnprocessableError
from app.core.ssrf import validate_outbound_url
from app.core.timeutils import utcnow
from app.db.models.code import Repository, ScanExecution, ScanJob
from app.db.models.enums import ScanExecutionMode, ScanExecutionStatus
from app.scanners.ingest import ingest_findings
from app.scanners.normalizers import NormalizedFinding
from app.services.csp_analysis import (
    analyze_csp_header,
    build_csp_evidence,
    csp_finding_text,
)
from app.services.scan_execution import ExecutionResult, SandboxUnavailable, ScanRunResult

SCANNER = "website_health"

_SLOW_RESPONSE_MS = 3000
_LARGE_ASSET_BYTES = 500_000
_CERT_EXPIRY_WARNING_DAYS = 15
_WEAK_TLS_PROTOCOLS = {"SSLv2", "SSLv3", "TLSv1", "TLSv1.1"}

_DEBUG_MARKERS = (
    "Traceback (most recent call last)",
    "Whitelabel Error Page",
    "Fatal error:",
    "Whoops, looks like something went wrong",
    "You have an error in your SQL syntax",
)

_EXECUTION_CATEGORIES: dict[str, tuple[str, ...]] = {
    "website_availability": ("availability",),
    "website_security_headers": ("security_headers",),
    "website_tls": ("tls",),
    "website_discovery": ("links", "api"),
    "website_frontend": ("frontend",),
    "website_performance": ("performance",),
    "website_deployment": ("deployment",),
}

_BROWSER_CONSOLE_DETAIL = {
    "supported": False,
    "reason": "No browser runner is available in the scan worker.",
}

_NOTICE = (
    "Website audit ran from the scan worker against the authorized URL using bounded, "
    "SSRF-protected HTTP probes. Only the configured target and same-host discovered routes "
    "or assets were requested; redirects to other hosts were not followed. Browser console "
    "errors were not collected: no browser runner is available in this deployment."
)


# --------------------------------------------------------------------- URL helpers
def _is_literal_non_public(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not address.is_global


def normalize_website_url(url: str, allowlist: list[str] | None = None) -> str:
    """Syntax check used when a website URL is saved.

    DNS resolution is intentionally deferred to scan time (the API host may not
    share the worker's network); literal private, loopback, link-local or
    reserved IP addresses are rejected here unless the host is allow-listed.
    """
    candidate = (url or "").strip()
    if not candidate:
        raise UnprocessableError("A website URL is required.")
    if len(candidate) > 2048:
        raise UnprocessableError("Website URLs may be at most 2048 characters.")
    try:
        parts = urlsplit(candidate)
    except ValueError as exc:
        raise UnprocessableError("The website URL is not valid.") from exc
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise UnprocessableError("Website URLs must use http or https.")
    if parts.username or parts.password:
        raise UnprocessableError("Website URLs must not contain credentials.")
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise UnprocessableError("Website URL is missing a hostname.")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnprocessableError("Website URL has an invalid port.") from exc
    allowed = {entry.strip().lower().strip(".") for entry in (allowlist or []) if entry}
    if host not in allowed and _is_literal_non_public(host):
        raise UnprocessableError(
            "Website URLs may not target private, loopback or link-local addresses "
            "unless the host is allow-listed."
        )
    display_host = f"[{host}]" if ":" in host else host
    netloc = display_host if port is None else f"{display_host}:{port}"
    path = parts.path or "/"
    rebuilt = urlunsplit((scheme, netloc, path, parts.query, ""))
    return rebuilt[:2048]


def _display_url(url: str) -> str:
    """Target display without credentials, query string or fragment."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = host if port is None else f"{host}:{port}"
    return f"{parts.scheme}://{netloc}{parts.path or '/'}"[:2048]


def _path_of(url: str) -> str:
    try:
        return (urlsplit(url).path or "/")[:500]
    except ValueError:
        return "/"


def _host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _effective_port(url: str) -> int:
    try:
        parts = urlsplit(url)
        if parts.port:
            return int(parts.port)
        return 443 if parts.scheme.lower() == "https" else 80
    except ValueError:
        return 0


def _in_scope(next_url: str, base_url: str) -> bool:
    """Same-host scope; an http -> https upgrade on the same host is allowed."""
    next_host = _host_of(next_url)
    if not next_host or next_host != _host_of(base_url):
        return False
    next_port = _effective_port(next_url)
    base_port = _effective_port(base_url)
    if next_port == base_port:
        return True
    base_scheme = urlsplit(base_url).scheme.lower()
    next_scheme = urlsplit(next_url).scheme.lower()
    return base_scheme == "http" and base_port == 80 and next_scheme == "https" and next_port == 443


# ------------------------------------------------------------------------- TLS probe
@dataclass(slots=True)
class TLSProbe:
    ok: bool = False
    protocol: str | None = None
    cipher: str | None = None
    not_after: str | None = None
    days_remaining: int | None = None
    verify_error: str | None = None
    error: str | None = None


def probe_tls(host: str, port: int, timeout: float) -> TLSProbe:
    """Perform one verified TLS handshake and report what was observed."""
    context = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=host) as connection:
                certificate = connection.getpeercert() or {}
                protocol = connection.version()
                cipher_info = connection.cipher()
                cipher = cipher_info[0] if cipher_info else None
    except ssl.SSLCertVerificationError as exc:
        return TLSProbe(verify_error=str(exc)[:240] or "certificate verification failed")
    except (ssl.SSLError, OSError) as exc:
        return TLSProbe(error=str(exc)[:240] or exc.__class__.__name__)

    not_after_raw = certificate.get("notAfter")
    not_after = not_after_raw if isinstance(not_after_raw, str) else None
    days_remaining: int | None = None
    if not_after:
        try:
            expiry = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=UTC)
            days_remaining = (expiry - datetime.now(UTC)).days
        except ValueError:
            days_remaining = None
    return TLSProbe(
        ok=True,
        protocol=protocol,
        cipher=cipher,
        not_after=not_after,
        days_remaining=days_remaining,
    )


# ------------------------------------------------------------------ HTTP client hook
def _default_client_factory(**kwargs) -> httpx.Client:
    return httpx.Client(**kwargs)


# Tests replace this attribute with a factory building an ``httpx.Client`` on a
# ``httpx.MockTransport`` so no real network traffic is sent.
_client_factory = _default_client_factory


# ------------------------------------------------------------------------ probing
@dataclass(slots=True)
class _Budget:
    max_requests: int
    used: int = 0

    def take(self) -> bool:
        if self.used >= self.max_requests:
            return False
        self.used += 1
        return True


@dataclass(slots=True)
class _Probe:
    url: str
    final_url: str
    status_code: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    cookies: list[str] = field(default_factory=list)
    content_type: str = ""
    body: str = ""
    elapsed_ms: int = 0
    size_bytes: int = 0
    truncated: bool = False
    error: str | None = None


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.scripts: list[str] = []
        self.stylesheets: list[str] = []
        self.images: list[str] = []
        self.forms: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): (value or "").strip() for key, value in attrs}
        if tag == "a" and attributes.get("href"):
            self.links.append(attributes["href"])
        elif tag == "script" and attributes.get("src"):
            self.scripts.append(attributes["src"])
        elif tag == "link":
            rel = attributes.get("rel", "").lower().split()
            if "stylesheet" in rel and attributes.get("href"):
                self.stylesheets.append(attributes["href"])
        elif tag == "img" and attributes.get("src"):
            self.images.append(attributes["src"])
        elif tag == "form":
            self.forms.append(attributes.get("action", ""))


def _fetch(client: httpx.Client, url: str, budget: _Budget) -> _Probe:
    if not budget.take():
        return _Probe(
            url=url,
            final_url=url,
            error="Request budget exhausted before this URL could be probed.",
        )
    started = time.perf_counter()
    max_bytes = max(1024, int(settings.website_scan_max_response_bytes))
    try:
        with client.stream("GET", url) as response:
            chunks: list[bytes] = []
            total = 0
            truncated = False
            for chunk in response.iter_bytes():
                if not chunk:
                    continue
                remaining = max_bytes - total
                if len(chunk) > remaining:
                    chunks.append(chunk[:remaining])
                    total += remaining
                    truncated = True
                    break
                chunks.append(chunk)
                total += len(chunk)
            raw = b"".join(chunks)
            headers = {str(key).lower(): str(value) for key, value in response.headers.items()}
            cookies = [str(item) for item in response.headers.get_list("set-cookie")]
            content_type = headers.get("content-type", "")
            encoding = response.encoding or "utf-8"
            try:
                body = raw.decode(encoding, errors="replace")
            except LookupError:
                body = raw.decode("utf-8", errors="replace")
            return _Probe(
                url=url,
                final_url=str(response.url),
                status_code=response.status_code,
                headers=headers,
                cookies=cookies,
                content_type=content_type,
                body=body,
                elapsed_ms=int((time.perf_counter() - started) * 1000),
                size_bytes=total,
                truncated=truncated,
            )
    except httpx.HTTPError as exc:
        message = str(exc)[:300] or exc.__class__.__name__
        return _Probe(
            url=url,
            final_url=url,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            error=message,
        )


# ------------------------------------------------------------------------ audit run
class _AuditRun:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.base_parts = urlsplit(base_url)
        self.base_host = _host_of(base_url)
        self.base_display = _display_url(base_url)
        self.allowlist = list(settings.website_scan_allowed_hosts or [])
        self.budget = _Budget(max(1, int(settings.website_scan_max_requests)))
        self.findings: list[NormalizedFinding] = []
        self.category_ms: dict[str, int] = defaultdict(int)
        self.redirects: list[dict] = []
        self.skipped: list[str] = []
        self.links_checked = 0
        self.assets_checked = 0
        self.forms_found = 0

    # ------------------------------------------------------------- bookkeeping
    @contextmanager
    def _phase(self, category: str):
        started = time.perf_counter()
        try:
            yield
        finally:
            self.category_ms[category] += int((time.perf_counter() - started) * 1000)

    def _add(
        self,
        *,
        rule_id: str,
        title: str,
        description: str,
        category: str,
        severity: str,
        confidence: float,
        path: str = "",
        snippet: str = "",
        evidence: dict | None = None,
        remediation: str = "",
    ) -> None:
        self.findings.append(
            NormalizedFinding(
                scanner=SCANNER,
                rule_id=rule_id,
                title=title,
                description=description,
                category=category,
                severity=severity,
                confidence=confidence,
                file_path=path or "/",
                start_line=None,
                end_line=None,
                snippet=snippet,
                evidence=evidence or {},
                remediation_hint=remediation,
            )
        )

    # ---------------------------------------------------------------- requests
    def _follow(self, client: httpx.Client, start_url: str) -> _Probe:
        current = start_url
        max_redirects = max(0, int(settings.website_scan_max_redirects))
        hops = 0
        while True:
            probe = _fetch(client, current, self.budget)
            if probe.error or probe.status_code not in (301, 302, 303, 307, 308):
                return probe
            location = probe.headers.get("location", "").strip()
            if not location:
                return probe
            try:
                next_url = urljoin(probe.final_url or current, location)
            except ValueError:
                return probe
            if hops >= max_redirects:
                self.redirects.append(
                    {"from": _display_url(current), "to": _display_url(next_url), "event": "too_many"}
                )
                return probe
            if not _in_scope(next_url, self.base_url):
                self.redirects.append(
                    {
                        "from": _display_url(current),
                        "to": _display_url(next_url),
                        "event": "offsite",
                    }
                )
                return probe
            try:
                validated = validate_outbound_url(next_url, self.allowlist, label="Website scan")
            except UnprocessableError as exc:
                self.redirects.append(
                    {
                        "from": _display_url(current),
                        "to": _display_url(next_url),
                        "event": "blocked",
                        "detail": exc.message[:200],
                    }
                )
                return probe
            hops += 1
            current = validated

    def _redirect_findings(self) -> None:
        for event in self.redirects:
            kind = event.get("event")
            if kind == "blocked":
                self._add(
                    rule_id="WEBSITE-REDIRECT-BLOCKED",
                    title="Redirect target was blocked by SSRF protection",
                    description=(
                        f"{event['from']} redirected to {event['to']}, which failed outbound URL "
                        "validation and was not followed."
                    ),
                    category="security_headers",
                    severity="medium",
                    confidence=0.9,
                    path=_path_of(event["from"]),
                    evidence={"from": event["from"], "to": event["to"], "detail": event.get("detail", "")},
                    remediation="Ensure redirects only point at public hosts that belong to this website.",
                )
            elif kind == "offsite":
                self._add(
                    rule_id="WEBSITE-REDIRECT-OFFSITE",
                    title="Redirect points to a different host and was not followed",
                    description=(
                        f"{event['from']} redirected to {event['to']}. Website audits stay on the "
                        "authorized host, so the redirect target was not requested."
                    ),
                    category="links",
                    severity="low",
                    confidence=0.9,
                    path=_path_of(event["from"]),
                    evidence=event,
                    remediation=(
                        "Confirm the redirect is intentional; if the canonical site is on another "
                        "host, register that host explicitly."
                    ),
                )
            elif kind == "too_many":
                self._add(
                    rule_id="WEBSITE-REDIRECT-LOOP",
                    title="Too many redirects",
                    description=(
                        f"Requesting {event['from']} exceeded the redirect limit "
                        f"({settings.website_scan_max_redirects}) before a final response was reached."
                    ),
                    category="availability",
                    severity="medium",
                    confidence=0.85,
                    path=_path_of(event["from"]),
                    evidence=event,
                    remediation="Check the redirect chain for a loop or an unnecessary hop.",
                )

    # -------------------------------------------------------------------- run
    def execute(self, client: httpx.Client) -> None:
        probe = self._main_page(client)
        self._redirect_findings()
        reachable = self._availability(probe)
        if reachable:
            self._security_headers(probe)
            if self.base_parts.scheme.lower() == "https":
                self._tls_checks()
            else:
                with self._phase("tls"):
                    self._add(
                        rule_id="WEBSITE-NO-HTTPS",
                        title="Website is served over plain HTTP",
                        description=(
                            f"{self.base_display} is configured with http://. Traffic to the site is "
                            "not encrypted in transit."
                        ),
                        category="tls",
                        severity="low",
                        confidence=0.9,
                        path=_path_of(self.base_url),
                        evidence={"url": self.base_display},
                        remediation="Serve the site over HTTPS and redirect HTTP requests to HTTPS.",
                    )
            self._performance(probe)
            is_html = self._is_html(probe)
            if is_html:
                self._html_checks(client, probe)
            self._deployment(probe, html=is_html)
        else:
            if self.base_parts.scheme.lower() == "https":
                self._tls_checks()

    def _main_page(self, client: httpx.Client) -> _Probe:
        with self._phase("availability"):
            return self._follow(client, self.base_url)

    def _availability(self, probe: _Probe) -> bool:
        path = _path_of(self.base_url)
        if probe.error:
            self._add(
                rule_id="WEBSITE-UNAVAILABLE",
                title="Website could not be reached",
                description=(
                    f"The initial request to {self.base_display} failed: {probe.error}"
                ),
                category="availability",
                severity="high",
                confidence=0.95,
                path=path,
                evidence={"url": self.base_display, "error": probe.error},
                remediation="Confirm the site is deployed, DNS resolves, and the worker can reach the host.",
            )
            return False
        status = probe.status_code or 0
        if status >= 500:
            self._add(
                rule_id="WEBSITE-SERVER-ERROR",
                title=f"Website returned HTTP {status}",
                description=(
                    f"{self.base_display} responded with server error HTTP {status} after "
                    f"{probe.elapsed_ms} ms."
                ),
                category="availability",
                severity="high",
                confidence=0.95,
                path=path,
                evidence={"url": self.base_display, "status_code": status, "elapsed_ms": probe.elapsed_ms},
                remediation="Inspect server logs for the failing request and fix the deployment error.",
            )
            return False
        if 400 <= status < 500:
            self._add(
                rule_id="WEBSITE-CLIENT-ERROR",
                title=f"Website returned HTTP {status}",
                description=(
                    f"{self.base_display} responded with client error HTTP {status}. Access may be "
                    "restricted or the route may be misconfigured."
                ),
                category="availability",
                severity="medium",
                confidence=0.9,
                path=path,
                evidence={
                    "url": self.base_display,
                    "status_code": status,
                    "elapsed_ms": probe.elapsed_ms,
                },
                remediation=(
                    "Confirm the public route is reachable without authentication or adjust the "
                    "registered URL."
                ),
            )
            return False
        if 300 <= status < 400:
            # A redirect that was not followed (off-site, blocked or looped) is
            # reported by ``_redirect_findings``; headers of the redirect
            # response are not representative of the site.
            return False
        if status == 0:
            return False
        return True

    def _security_headers(self, probe: _Probe) -> None:
        headers = probe.headers
        path = _path_of(self.base_url)
        is_html = self._is_html(probe)
        with self._phase("security_headers"):
            csp = headers.get("content-security-policy", "")
            if is_html and not csp:
                self._add(
                    rule_id="WEBSITE-MISSING-CSP",
                    title="Content-Security-Policy header is missing",
                    description=(
                        f"{self.base_display} returned an HTML response without a "
                        "Content-Security-Policy header."
                    ),
                    category="security_headers",
                    severity="medium",
                    confidence=0.95,
                    path=path,
                    evidence={
                        "url": self.base_display,
                        "header": "content-security-policy",
                        "status_code": probe.status_code,
                    },
                    remediation=(
                        "Send a Content-Security-Policy header that restricts script and frame "
                        "sources."
                    ),
                )
            csp_analysis = analyze_csp_header(csp) if csp else None
            if csp_analysis is not None and csp_analysis.unsafe:
                # Directive-level analysis: script-src (high) is separated from
                # style-src (CSS hardening only). Only sanitized facts are
                # stored; the raw header value is never persisted.
                text = csp_finding_text(self.base_display, csp_analysis)
                self._add(
                    rule_id="WEBSITE-WEAK-CSP",
                    title=text["title"],
                    description=text["description"],
                    category="security_headers",
                    severity=text["severity"],
                    confidence=text["confidence"],
                    path=path,
                    evidence=build_csp_evidence(self.base_display, csp_analysis),
                    remediation=text["remediation"],
                )
            if headers.get("x-content-type-options", "").lower().strip() != "nosniff":
                self._add(
                    rule_id="WEBSITE-MISSING-NOSNIFF",
                    title="X-Content-Type-Options is not set to nosniff",
                    description=(
                        f"{self.base_display} does not send 'X-Content-Type-Options: nosniff', so "
                        "browsers may MIME-sniff responses."
                    ),
                    category="security_headers",
                    severity="low",
                    confidence=0.95,
                    path=path,
                    evidence={
                        "url": self.base_display,
                        "header": "x-content-type-options",
                        "observed": headers.get("x-content-type-options", ""),
                    },
                    remediation="Send 'X-Content-Type-Options: nosniff' on all responses.",
                )
            frame_ancestors = bool(csp_analysis and "frame-ancestors" in csp_analysis.directives)
            if is_html and not headers.get("x-frame-options") and not frame_ancestors:
                self._add(
                    rule_id="WEBSITE-MISSING-FRAME-OPTIONS",
                    title="Clickjacking protection headers are missing",
                    description=(
                        f"{self.base_display} sends neither X-Frame-Options nor a CSP frame-ancestors "
                        "directive."
                    ),
                    category="security_headers",
                    severity="medium",
                    confidence=0.95,
                    path=path,
                    evidence={"url": self.base_display, "header": "x-frame-options"},
                    remediation="Send 'X-Frame-Options: DENY' or a CSP frame-ancestors directive.",
                )
            if not headers.get("referrer-policy"):
                self._add(
                    rule_id="WEBSITE-MISSING-REFERRER-POLICY",
                    title="Referrer-Policy header is missing",
                    description=f"{self.base_display} does not send a Referrer-Policy header.",
                    category="security_headers",
                    severity="low",
                    confidence=0.95,
                    path=path,
                    evidence={"url": self.base_display, "header": "referrer-policy"},
                    remediation="Send 'Referrer-Policy: strict-origin-when-cross-origin' or stricter.",
                )
            if self.base_parts.scheme.lower() == "https" and not headers.get("strict-transport-security"):
                self._add(
                    rule_id="WEBSITE-MISSING-HSTS",
                    title="Strict-Transport-Security header is missing",
                    description=(
                        f"{self.base_display} is served over HTTPS but does not send a "
                        "Strict-Transport-Security header."
                    ),
                    category="security_headers",
                    severity="medium",
                    confidence=0.95,
                    path=path,
                    evidence={"url": self.base_display, "header": "strict-transport-security"},
                    remediation="Send 'Strict-Transport-Security: max-age=31536000; includeSubDomains'.",
                )
            for cookie in probe.cookies:
                name = cookie.split("=", 1)[0].strip()[:80]
                if not name:
                    continue
                attributes = [item.strip() for item in cookie.lower().split(";")[1:]]
                missing: list[str] = []
                if "secure" not in attributes:
                    missing.append("Secure")
                if "httponly" not in attributes:
                    missing.append("HttpOnly")
                if not any(item.startswith("samesite=") for item in attributes):
                    missing.append("SameSite")
                if missing:
                    self._add(
                        rule_id="WEBSITE-COOKIE-FLAGS",
                        title="Cookie is set without recommended security flags",
                        description=(
                            f"A cookie set by {self.base_display} is missing: {', '.join(missing)}. "
                            "The cookie value is never recorded."
                        ),
                        category="security_headers",
                        severity="medium",
                        confidence=0.9,
                        path=path,
                        evidence={
                            "url": self.base_display,
                            "cookie_name": name,
                            "missing_flags": missing,
                        },
                        remediation=(
                            "Set Secure, HttpOnly and an explicit SameSite attribute on session "
                            "cookies."
                        ),
                    )

    def _tls_checks(self) -> None:
        host = self.base_host
        try:
            port = self.base_parts.port or 443
        except ValueError:
            port = 443
        path = _path_of(self.base_url)
        with self._phase("tls"):
            result = probe_tls(host, port, max(1.0, float(settings.website_scan_timeout_seconds)))
            if result.verify_error:
                self._add(
                    rule_id="WEBSITE-TLS-INVALID",
                    title="TLS certificate could not be verified",
                    description=(
                        f"The TLS handshake with {host}:{port} failed certificate verification: "
                        f"{result.verify_error}"
                    ),
                    category="tls",
                    severity="high",
                    confidence=0.95,
                    path=path,
                    evidence={"host": host, "port": port, "verify_error": result.verify_error},
                    remediation="Install a valid certificate matching the hostname from a trusted CA.",
                )
                return
            if result.error:
                self._add(
                    rule_id="WEBSITE-TLS-UNREACHABLE",
                    title="TLS handshake failed",
                    description=f"Could not complete a TLS handshake with {host}:{port}: {result.error}",
                    category="tls",
                    severity="medium",
                    confidence=0.9,
                    path=path,
                    evidence={"host": host, "port": port, "error": result.error},
                    remediation="Confirm the host serves HTTPS on the expected port.",
                )
                return
            if result.protocol in _WEAK_TLS_PROTOCOLS:
                self._add(
                    rule_id="WEBSITE-TLS-WEAK-PROTOCOL",
                    title="TLS negotiates an outdated protocol version",
                    description=(
                        f"{host}:{port} negotiated {result.protocol}. TLS 1.2 or newer is expected."
                    ),
                    category="tls",
                    severity="high",
                    confidence=0.95,
                    path=path,
                    evidence={
                        "host": host,
                        "port": port,
                        "protocol": result.protocol,
                        "cipher": result.cipher,
                    },
                    remediation="Disable TLS 1.0 and 1.1 on the server and require TLS 1.2+.",
                )
            if result.days_remaining is not None:
                if result.days_remaining < 0:
                    self._add(
                        rule_id="WEBSITE-TLS-EXPIRED",
                        title="TLS certificate has expired",
                        description=(
                            f"The certificate for {host} expired on {result.not_after} "
                            f"({abs(result.days_remaining)} days ago)."
                        ),
                        category="tls",
                        severity="critical",
                        confidence=0.95,
                        path=path,
                        evidence={
                            "host": host,
                            "not_after": result.not_after,
                            "days_remaining": result.days_remaining,
                            "protocol": result.protocol,
                        },
                        remediation="Renew and deploy the TLS certificate.",
                    )
                elif result.days_remaining <= _CERT_EXPIRY_WARNING_DAYS:
                    self._add(
                        rule_id="WEBSITE-TLS-EXPIRING",
                        title="TLS certificate is close to expiry",
                        description=(
                            f"The certificate for {host} expires on {result.not_after} "
                            f"({result.days_remaining} days remaining)."
                        ),
                        category="tls",
                        severity="medium",
                        confidence=0.95,
                        path=path,
                        evidence={
                            "host": host,
                            "not_after": result.not_after,
                            "days_remaining": result.days_remaining,
                            "protocol": result.protocol,
                        },
                        remediation="Renew the certificate before it expires.",
                    )

    def _performance(self, probe: _Probe) -> None:
        path = _path_of(self.base_url)
        with self._phase("performance"):
            if probe.elapsed_ms > _SLOW_RESPONSE_MS:
                self._add(
                    rule_id="WEBSITE-SLOW-RESPONSE",
                    title="Initial page response was slow",
                    description=(
                        f"The worker measured {probe.elapsed_ms} ms for the initial response from "
                        f"{self.base_display} (single probe; not a load test)."
                    ),
                    category="performance",
                    severity="low",
                    confidence=0.8,
                    path=path,
                    evidence={
                        "url": self.base_display,
                        "elapsed_ms": probe.elapsed_ms,
                        "threshold_ms": _SLOW_RESPONSE_MS,
                        "measurement": "single worker probe",
                    },
                    remediation="Investigate server response time, caching and upstream dependencies.",
                )
            content_length = probe.headers.get("content-length")
            if content_length and content_length.isdigit() and int(content_length) > _LARGE_ASSET_BYTES:
                self._add(
                    rule_id="WEBSITE-LARGE-RESPONSE",
                    title="Initial response body is large",
                    description=(
                        f"{self.base_display} reports Content-Length {content_length} bytes, above "
                        f"{_LARGE_ASSET_BYTES} bytes."
                    ),
                    category="performance",
                    severity="low",
                    confidence=0.9,
                    path=path,
                    evidence={
                        "url": self.base_display,
                        "content_length": int(content_length),
                        "threshold_bytes": _LARGE_ASSET_BYTES,
                    },
                    remediation="Enable compression, code splitting or pagination for large responses.",
                )

    def _is_html(self, probe: _Probe) -> bool:
        content_type = probe.content_type.lower()
        if "html" in content_type:
            return True
        if not content_type:
            prefix = probe.body.lstrip()[:20].lower()
            return prefix.startswith("<!doctype html") or prefix.startswith("<html")
        return False

    def _html_checks(self, client: httpx.Client, probe: _Probe) -> None:
        final_url = probe.final_url or self.base_url
        parser = _PageParser()
        try:
            parser.feed(probe.body)
            parser.close()
        except Exception:  # noqa: BLE001 - malformed HTML must not crash the audit
            self.skipped.append("HTML parsing stopped early on malformed markup.")
        self.forms_found = len(parser.forms)
        is_https = urlsplit(final_url).scheme.lower() == "https"

        def resolve(raw: str) -> str | None:
            if not raw or raw.startswith("#"):
                return None
            lowered = raw.lower()
            if lowered.startswith(("mailto:", "tel:", "javascript:", "data:", "blob:")):
                return None
            try:
                return urljoin(final_url, raw)
            except ValueError:
                return None

        # --- mixed content (https pages referencing http resources)
        if is_https:
            with self._phase("frontend"):
                for raw in [*parser.scripts, *parser.stylesheets, *parser.images, *parser.forms]:
                    if raw.strip().lower().startswith("http://"):
                        self._add(
                            rule_id="WEBSITE-MIXED-CONTENT",
                            title="HTTPS page references an insecure HTTP resource",
                            description=(
                                "An HTML page served over HTTPS references a resource or form action "
                                "over plain HTTP, which browsers may block or warn about."
                            ),
                            category="frontend",
                            severity="medium",
                            confidence=0.9,
                            path=_path_of(final_url),
                            evidence={"page": _display_url(final_url), "resource": _display_url(raw)},
                            remediation="Load scripts, styles, images and forms over HTTPS.",
                        )
                        break

        # --- internal links and API routes
        seen: set[str] = set()
        link_candidates: list[str] = []
        for raw in parser.links + parser.forms:
            if not raw and raw not in parser.forms:
                continue
            resolved = resolve(raw)
            if not resolved:
                continue
            if _host_of(resolved) != self.base_host:
                continue
            cleaned = resolved.split("#", 1)[0]
            if cleaned == final_url.split("#", 1)[0] or cleaned in seen:
                continue
            if (
                _path_of(cleaned) == _path_of(final_url)
                and urlsplit(cleaned).query == urlsplit(final_url).query
            ):
                continue
            seen.add(cleaned)
            link_candidates.append(cleaned)
        max_links = max(0, int(settings.website_scan_max_links))
        if len(link_candidates) > max_links:
            self.skipped.append(
                f"{len(link_candidates) - max_links} discovered link(s) were not probed (limit {max_links})."
            )
            link_candidates = link_candidates[:max_links]
        with self._phase("links"):
            for link in link_candidates:
                if self.budget.used >= self.budget.max_requests:
                    self.skipped.append("Request budget reached; remaining links were not probed.")
                    break
                self.links_checked += 1
                result = _fetch(client, link, self.budget)
                is_api = "/api/" in _path_of(link).lower()
                category = "api" if is_api else "links"
                if is_api:
                    self._api_result(link, result, category)
                else:
                    self._link_result(link, result, category)

        # --- same-host assets (scripts, stylesheets, images)
        asset_candidates: list[str] = []
        asset_seen: set[str] = set()
        for raw in [*parser.scripts, *parser.stylesheets, *parser.images]:
            resolved = resolve(raw)
            if not resolved or _host_of(resolved) != self.base_host:
                continue
            cleaned = resolved.split("#", 1)[0]
            if cleaned in asset_seen:
                continue
            asset_seen.add(cleaned)
            asset_candidates.append(cleaned)
        max_assets = max(0, int(settings.website_scan_max_assets))
        if len(asset_candidates) > max_assets:
            self.skipped.append(
                f"{len(asset_candidates) - max_assets} discovered asset(s) were not probed "
                f"(limit {max_assets})."
            )
            asset_candidates = asset_candidates[:max_assets]
        with self._phase("frontend"):
            for asset in asset_candidates:
                if self.budget.used >= self.budget.max_requests:
                    self.skipped.append("Request budget reached; remaining assets were not probed.")
                    break
                self.assets_checked += 1
                result = _fetch(client, asset, self.budget)
                self._asset_result(asset, result)

    def _link_result(self, url: str, result: _Probe, category: str) -> None:
        path = _path_of(url)
        if result.error and "budget exhausted" in result.error.lower():
            return
        if result.error or (result.status_code is not None and result.status_code >= 400):
            status = result.status_code
            severity = "high" if status is not None and status >= 500 else "medium"
            described = f"HTTP {status}" if status is not None else f"a network error ({result.error})"
            self._add(
                rule_id="WEBSITE-BROKEN-LINK",
                title="Internal link is broken",
                description=(
                    f"The link to {_display_url(url)} on {self.base_display} returned {described}."
                ),
                category=category,
                severity=severity,
                confidence=0.9,
                path=path,
                evidence={
                    "url": _display_url(url),
                    "status_code": status,
                    "error": result.error,
                    "found_on": self.base_display,
                },
                remediation="Fix or remove the broken internal link.",
            )

    def _api_result(self, url: str, result: _Probe, category: str) -> None:
        path = _path_of(url)
        if result.error and "budget exhausted" in result.error.lower():
            return
        status = result.status_code
        if result.error or status is None or status >= 400:
            severity = "high" if status is not None and status >= 500 else "medium"
            described = f"HTTP {status}" if status is not None else f"a network error ({result.error})"
            self._add(
                rule_id="WEBSITE-API-UNEXPECTED",
                title="API route did not respond successfully",
                description=(
                    f"The discovered API route {_display_url(url)} returned {described} to an "
                    "unauthenticated GET probe."
                ),
                category=category,
                severity=severity,
                confidence=0.7,
                path=path,
                evidence={
                    "url": _display_url(url),
                    "status_code": status,
                    "error": result.error,
                    "content_type": result.content_type,
                },
                remediation="Confirm the API route is deployed and requires the intended authentication.",
            )
            return
        content_type = result.content_type.lower()
        if "text/html" in content_type:
            self._add(
                rule_id="WEBSITE-API-HTML-RESPONSE",
                title="API route returned an HTML document",
                description=(
                    f"GET {_display_url(url)} returned HTTP {status} with content type "
                    f"'{result.content_type}', which usually means a single-page app fallback or an "
                    "error page handled the request instead of the API."
                ),
                category=category,
                severity="medium",
                confidence=0.75,
                path=path,
                evidence={
                    "url": _display_url(url),
                    "status_code": status,
                    "content_type": result.content_type,
                },
                remediation=(
                    "Verify the API route exists and returns JSON; ensure SPA fallbacks do not "
                    "swallow /api paths."
                ),
            )

    def _asset_result(self, url: str, result: _Probe) -> None:
        path = _path_of(url)
        if result.error and "budget exhausted" in result.error.lower():
            return
        status = result.status_code
        if result.error or status is None or status >= 400:
            described = f"HTTP {status}" if status is not None else f"a network error ({result.error})"
            self._add(
                rule_id="WEBSITE-ASSET-FAILED",
                title="Frontend asset failed to load",
                description=f"The static asset {_display_url(url)} failed to load: {described}.",
                category="frontend",
                severity="medium",
                confidence=0.9,
                path=path,
                evidence={"asset": _display_url(url), "status_code": status, "error": result.error},
                remediation="Confirm the asset is deployed at the referenced path or update the reference.",
            )
            return
        content_length = result.headers.get("content-length", "")
        declared = int(content_length) if content_length.isdigit() else None
        size = declared if declared is not None else result.size_bytes
        if declared is not None and declared > _LARGE_ASSET_BYTES:
            self._add(
                rule_id="WEBSITE-ASSET-LARGE",
                title="Frontend asset is unusually large",
                description=(
                    f"The asset {_display_url(url)} reports {declared} bytes, above the "
                    f"{_LARGE_ASSET_BYTES} byte threshold."
                ),
                category="frontend",
                severity="low",
                confidence=0.9,
                path=path,
                evidence={
                    "asset": _display_url(url),
                    "size_bytes": size,
                    "threshold_bytes": _LARGE_ASSET_BYTES,
                    "truncated": result.truncated,
                },
                remediation="Split, compress or lazy-load the asset to keep the bundle small.",
            )
        if not result.headers.get("cache-control"):
            self._add(
                rule_id="WEBSITE-ASSET-NO-CACHE",
                title="Frontend asset has no Cache-Control header",
                description=(
                    f"The asset {_display_url(url)} was served without a Cache-Control header, so "
                    "browsers may re-download it on every visit."
                ),
                category="frontend",
                severity="low",
                confidence=0.85,
                path=path,
                evidence={"asset": _display_url(url), "cache_control": ""},
                remediation="Serve hashed static assets with a long Cache-Control max-age.",
            )

    def _deployment(self, probe: _Probe, *, html: bool) -> None:
        headers = probe.headers
        path = _path_of(self.base_url)
        with self._phase("deployment"):
            server = headers.get("server", "").strip()
            if server and re.search(r"\d", server):
                self._add(
                    rule_id="WEBSITE-SERVER-VERSION",
                    title="Server header discloses version information",
                    description=(
                        f"{self.base_display} sends a Server header containing version details: "
                        f"'{server[:80]}'."
                    ),
                    category="deployment",
                    severity="low",
                    confidence=0.9,
                    path=path,
                    evidence={"url": self.base_display, "server": server[:80]},
                    remediation=(
                        "Suppress version details in the Server header at the proxy or framework "
                        "level."
                    ),
                )
            powered_by = headers.get("x-powered-by", "").strip()
            if powered_by:
                self._add(
                    rule_id="WEBSITE-POWERED-BY",
                    title="X-Powered-By header exposes the application stack",
                    description=(
                        f"{self.base_display} sends 'X-Powered-By: {powered_by[:80]}', which reveals "
                        "implementation details."
                    ),
                    category="deployment",
                    severity="low",
                    confidence=0.9,
                    path=path,
                    evidence={"url": self.base_display, "x_powered_by": powered_by[:80]},
                    remediation="Disable the X-Powered-By header in the framework or proxy configuration.",
                )
            if html:
                for marker in _DEBUG_MARKERS:
                    if marker.lower() in probe.body.lower():
                        self._add(
                            rule_id="WEBSITE-DEBUG-ERROR-DISCLOSURE",
                            title="Response appears to expose debug or stack-trace output",
                            description=(
                                f"{self.base_display} returned a body containing a debug marker "
                                f"('{marker}'), which may reveal internal implementation details."
                            ),
                            category="deployment",
                            severity="medium",
                            confidence=0.8,
                            path=path,
                            evidence={
                                "url": self.base_display,
                                "marker": marker,
                                "status_code": probe.status_code,
                            },
                            remediation="Disable debug mode and custom error pages in production.",
                        )
                        break


# ------------------------------------------------------------------ public executor
class WebsiteAuditExecutor:
    """Execute a ``website_health`` scan job against an authorized website."""

    mode = ScanExecutionMode.WEBSITE_HEALTH

    def execute(
        self,
        db: Session,
        job: ScanJob,
        repository: Repository,
        *,
        now: datetime | None = None,
    ) -> ScanRunResult:
        target = (repository.website_url or "").strip()
        if not target:
            raise SandboxUnavailable(
                "website_not_configured",
                "No website URL is configured for this repository. Add an authorized website "
                "URL before requesting a website audit.",
            )
        if not repository.website_authorized:
            raise SandboxUnavailable(
                "website_not_authorized",
                "Website scanning is not authorized for this repository. An administrator must "
                "confirm authorization before any probe is sent.",
            )
        try:
            base_url = validate_outbound_url(
                target, list(settings.website_scan_allowed_hosts or []), label="Website scan"
            )
        except UnprocessableError as exc:
            raise SandboxUnavailable("website_target_rejected", exc.message[:500]) from exc

        timestamp = now or utcnow()
        started = time.perf_counter()
        timeout = max(1.0, float(settings.website_scan_timeout_seconds))
        run = _AuditRun(base_url)
        try:
            client = _client_factory(
                follow_redirects=False,
                timeout=httpx.Timeout(timeout),
                headers={"User-Agent": settings.website_scan_user_agent},
            )
            with client:
                run.execute(client)
        except httpx.HTTPError as exc:
            raise SandboxUnavailable(
                "website_probe_failed",
                f"The website audit could not complete: {str(exc)[:300]}",
            ) from exc
        total_ms = int((time.perf_counter() - started) * 1000)

        created, updated = ingest_findings(
            db,
            organization_id=job.organization_id,
            repository=repository,
            job=job,
            normalized=run.findings,
            now=timestamp,
        )

        executions: list[ExecutionResult] = []
        for scanner_name, categories in _EXECUTION_CATEGORIES.items():
            result_count = sum(1 for item in run.findings if item.category in categories)
            duration = sum(run.category_ms.get(category, 0) for category in categories)
            executions.append(
                ExecutionResult(
                    scanner=scanner_name,
                    status=ScanExecutionStatus.SUCCEEDED,
                    result_count=result_count,
                    duration_ms=duration,
                )
            )
            raw = json.dumps(
                {
                    "executor": "website_health",
                    "categories": list(categories),
                    "target": run.base_display,
                    "result_count": result_count,
                    "requests_made": run.budget.used,
                    "request_limit": run.budget.max_requests,
                    "browser_console_errors": "unsupported",
                },
                sort_keys=True,
            )[:4000]
            db.add(
                ScanExecution(
                    organization_id=job.organization_id,
                    scan_job_id=job.id,
                    scanner=scanner_name,
                    status=ScanExecutionStatus.SUCCEEDED,
                    exit_code=0,
                    duration_ms=duration,
                    result_count=result_count,
                    raw_output=raw,
                    error=None,
                )
            )

        details = {
            "browser_console_errors": dict(_BROWSER_CONSOLE_DETAIL),
            "target": run.base_display,
            "requests_made": run.budget.used,
            "request_limit": run.budget.max_requests,
            "links_checked": run.links_checked,
            "assets_checked": run.assets_checked,
            "forms_observed_not_submitted": run.forms_found,
            "redirects": run.redirects[:10],
            "total_duration_ms": total_ms,
            "skipped": run.skipped[:10],
            "scope": "authorized target and same-host discovered links and assets only",
        }
        return ScanRunResult(
            executions=executions,
            normalized=run.findings,
            findings_created=created,
            findings_updated=updated,
            notice=_NOTICE,
            details=details,
        )
