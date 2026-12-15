"""Turn normalized scanner output into findings and occurrences."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.redaction import merge_counts, redact, redact_mapping
from app.core.timeutils import utcnow
from app.db.models.code import Finding, FindingEvent, FindingOccurrence, Repository, ScanJob
from app.db.models.enums import FindingKind, FindingStatus
from app.scanners.normalizers import NormalizedFinding

logger = get_logger(__name__)

_MAX_SNIPPET_FOR_FINGERPRINT = 200


def _redact_normalized(
    item: NormalizedFinding, counts: dict[str, int]
) -> NormalizedFinding:
    """Strip secrets from scanner output before anything is persisted.

    Findings quote repository source, so any credential visible to a scanner
    would otherwise be copied into the database verbatim (audit finding F6).
    Locations and evidence structure are preserved — only secret values are
    replaced with ``[REDACTED:<kind>]`` markers.
    """
    title = redact(item.title)
    description = redact(item.description)
    snippet = redact(item.snippet)
    evidence, evidence_counts = redact_mapping(item.evidence)
    for outcome in (title, description, snippet):
        merge_counts(counts, outcome.counts)
    merge_counts(counts, evidence_counts)
    return NormalizedFinding(
        scanner=item.scanner,
        rule_id=item.rule_id,
        title=title.text,
        description=description.text,
        category=item.category,
        severity=item.severity,
        confidence=item.confidence,
        file_path=item.file_path,
        start_line=item.start_line,
        end_line=item.end_line,
        snippet=snippet.text,
        evidence=evidence,
        remediation_hint=item.remediation_hint,
    )


def compute_fingerprint(finding: NormalizedFinding) -> str:
    """Stable identity for a finding across scans.

    Rule, path and the normalized code snippet. Line numbers are deliberately
    excluded: unrelated edits above a line must not create a duplicate finding.
    When a tool gives no snippet (Ruff reports locations only) the start line is
    the best available discriminator, so it is included as a fallback.
    """
    snippet = " ".join(finding.snippet.split())[:_MAX_SNIPPET_FOR_FINGERPRINT]
    discriminator = snippet or f"line:{finding.start_line or 0}"
    key = f"{finding.scanner}|{finding.rule_id}|{finding.file_path}|{discriminator}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def ingest_findings(
    db: Session,
    *,
    organization_id: uuid.UUID,
    repository: Repository,
    job: ScanJob | None,
    normalized: list[NormalizedFinding],
    now: datetime | None = None,
) -> tuple[int, int]:
    """Upsert findings. Returns ``(created, updated)``."""
    timestamp = now or utcnow()
    is_demo = job is not None and job.execution_mode == "demo_fixture"
    created = 0
    updated = 0
    redaction_counts: dict[str, int] = {}
    normalized = [_redact_normalized(item, redaction_counts) for item in normalized]
    if redaction_counts:
        # Counts only — the redacted values themselves must never reach logs.
        logger.info(
            "findings.redacted",
            extra={"repository_id": str(repository.id), "redactions": redaction_counts},
        )

    for item in normalized:
        fingerprint = compute_fingerprint(item)
        existing = (
            db.execute(
                select(Finding).where(
                    Finding.repository_id == repository.id,
                    Finding.fingerprint == fingerprint,
                )
            )
            .scalars()
            .first()
        )

        if existing is None:
            finding = Finding(
                organization_id=organization_id,
                repository_id=repository.id,
                fingerprint=fingerprint,
                rule_id=item.rule_id,
                title=item.title,
                description=item.description,
                category=item.category,
                severity=item.severity,
                confidence=item.confidence,
                kind=FindingKind.SCANNER,
                status=FindingStatus.OPEN,
                scanner=item.scanner,
                file_path=item.file_path,
                start_line=item.start_line,
                end_line=item.end_line,
                snippet=item.snippet,
                evidence=item.evidence,
                remediation_hint=item.remediation_hint,
                branch=job.branch if job else repository.default_branch,
                commit_sha=job.commit_sha if job else None,
                first_seen_at=timestamp,
                last_seen_at=timestamp,
                occurrence_count=1,
                is_demo=is_demo,
            )
            db.add(finding)
            db.flush()
            created += 1
        else:
            finding = existing
            finding.last_seen_at = timestamp
            finding.occurrence_count = int(finding.occurrence_count or 0) + 1
            if finding.status == FindingStatus.FIXED:
                # The issue is back. Reopen it and leave a trail; never silently
                # flip a resolved finding without history.
                finding.status = FindingStatus.OPEN
                finding.resolved_at = None
                finding.resolved_by_id = None
                db.add(
                    FindingEvent(
                        organization_id=organization_id,
                        finding_id=finding.id,
                        event_type="reopened",
                        message="Scanner reported this finding again after it was marked fixed.",
                        data={"scan_job_id": str(job.id) if job else None},
                    )
                )
            updated += 1

        db.add(
            FindingOccurrence(
                organization_id=organization_id,
                finding_id=finding.id,
                scan_job_id=job.id if job else None,
                commit_sha=job.commit_sha if job else None,
                branch=job.branch if job else repository.default_branch,
                file_path=item.file_path,
                start_line=item.start_line,
                snippet=item.snippet,
                detected_at=timestamp,
                is_demo=is_demo,
            )
        )

    return created, updated
