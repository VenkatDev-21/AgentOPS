"""Regression tests for audit finding F6 (secret redaction in findings).

Scanner output quotes repository source, so credentials visible to a scanner
must be masked before persistence, before display and before any LLM prompt.
All values below are synthetic test fixtures, never real credentials.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.redaction import redact
from app.core.timeutils import utcnow
from app.db.models.code import Finding, FindingOccurrence, Repository
from app.db.models.enums import FindingKind, FindingStatus
from app.db.session import SessionLocal
from app.scanners.ingest import ingest_findings
from app.scanners.normalizers import NormalizedFinding
from tests.conftest import auth_header, login

RAW_KEY = "AKIAIOSFODNN7EXAMPLE"
RAW_PASSWORD = "hunter2-staging-password"
RAW_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODAxfQ.s3cr3t-S1gn4tur3"


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _demo_repository(client, headers, full_name: str) -> dict:
    response = client.post(
        "/api/v1/code/repositories",
        json={
            "full_name": full_name,
            "description": "Synthetic repository used by the demo",
            "default_branch": "main",
            "language": "python",
            "is_demo": True,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _synthetic_finding() -> NormalizedFinding:
    return NormalizedFinding(
        scanner="unit-test",
        rule_id="SEC001",
        title=f"Hardcoded credential: password={RAW_PASSWORD}",
        description=f"The AWS access key {RAW_KEY} is embedded in source.",
        category="security",
        severity="high",
        confidence=0.9,
        file_path="app/config.py",
        start_line=10,
        end_line=12,
        snippet=f'API_KEY = "{RAW_KEY}"\npassword = "{RAW_PASSWORD}"',
        evidence={"lines": [10, 11], "quote": f"bearer {RAW_JWT} in header"},
    )


def test_ingest_masks_secrets_before_persistence(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    _demo_repository(client, headers, "acme/redaction")

    with SessionLocal() as session:
        repository = (
            session.execute(select(Repository).where(Repository.full_name == "acme/redaction"))
            .scalars()
            .one()
        )
        created_count, updated = ingest_findings(
            session,
            organization_id=repository.organization_id,
            repository=repository,
            job=None,
            normalized=[_synthetic_finding()],
        )
        assert (created_count, updated) == (1, 0)
        session.commit()

        finding = session.execute(select(Finding)).scalars().one()
        assert RAW_KEY not in finding.title
        assert RAW_KEY not in finding.description
        assert RAW_PASSWORD not in finding.snippet
        assert "[REDACTED:" in finding.title
        assert "[REDACTED:" in finding.description
        assert "[REDACTED:" in finding.snippet
        # Evidence structure and locations are preserved.
        assert finding.file_path == "app/config.py"
        assert finding.start_line == 10
        assert finding.end_line == 12
        assert finding.evidence["lines"] == [10, 11]
        assert RAW_JWT not in str(finding.evidence)
        assert "[REDACTED:" in finding.evidence["quote"]

        occurrence = session.execute(select(FindingOccurrence)).scalars().one()
        assert RAW_KEY not in occurrence.snippet
        assert "[REDACTED:" in occurrence.snippet


def test_findings_api_masks_legacy_unredacted_rows(client, demo_accounts):
    """Rows persisted before ingest-time redaction must still be masked on read."""
    headers = _headers(client, demo_accounts)
    _demo_repository(client, headers, "acme/legacy")

    with SessionLocal() as session:
        repository = (
            session.execute(select(Repository).where(Repository.full_name == "acme/legacy"))
            .scalars()
            .one()
        )
        finding = Finding(
            organization_id=repository.organization_id,
            repository_id=repository.id,
            fingerprint="legacy-secret-row",
            rule_id="LEGACY001",
            title="Legacy finding",
            description=f"Uses {RAW_KEY}",
            category="security",
            severity="high",
            confidence=0.9,
            kind=FindingKind.SCANNER,
            status=FindingStatus.OPEN,
            scanner="unit-test",
            file_path="app/config.py",
            start_line=1,
            end_line=1,
            snippet=f"password = '{RAW_PASSWORD}'",
            evidence={"quote": RAW_JWT},
            remediation_hint="",
            branch="main",
            first_seen_at=utcnow(),
            last_seen_at=utcnow(),
            occurrence_count=1,
            is_demo=True,
        )
        session.add(finding)
        session.commit()
        finding_id = str(finding.id)

    detail = client.get(f"/api/v1/code/findings/{finding_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert RAW_KEY not in payload["description"]
    assert RAW_PASSWORD not in payload["snippet"]
    assert RAW_JWT not in str(payload["evidence"])
    assert "[REDACTED:" in payload["description"]
    assert "[REDACTED:" in payload["snippet"]
    assert payload["evidence"]["quote"].startswith("[REDACTED:")

    listing = client.get("/api/v1/code/findings", headers=headers)
    assert listing.status_code == 200, listing.text


@pytest.mark.parametrize(
    "raw",
    [
        'API_TOKEN = "sk_live_demo_do_not_use_1234"',
        'client_secret: "abc123-super-secret-value"',
        'auth_token = "opaque-value-123"',
        'SECRET_KEY = "django-insecure-abc"',
        # Built at runtime so the repo never contains a literal Stripe-shaped
        # key; the redactor must still mask provider tokens without an assignment.
        "sk_" + "live_" + "TESTONLY" + "0" * 16,
        "ghp_" + "a" * 36,
        "xoxb-1234567890-abcdefghij",
    ],
)
def test_redaction_covers_compound_names_and_provider_tokens(raw):
    """F6 follow-up: ``API_TOKEN`` and provider-prefixed tokens must be masked.

    The original pattern only listed ``password``/``api_key``/``access_token``,
    so a finding quoting ``API_TOKEN = "sk_live_..."`` was stored verbatim.
    """
    outcome = redact(raw)
    assert "[REDACTED:" in outcome.text
    assert sum(outcome.counts.values()) >= 1


def test_redaction_leaves_harmless_identifiers_alone():
    """The patterns must stay narrow enough to keep diagnostics readable."""
    for harmless in ('token_type = "bearer"', "max_tokens = 4096", "len(tokens) == 0"):
        assert redact(harmless).text == harmless
