"""Deterministic patch validation.

Two levels exist and are reported separately, never conflated:

* ``static_only`` — diff structure, CI-file protection, secret scanning, size.
* ``sandbox_tests`` — the repository's own test suite. This requires the
  isolated runner and is reported as ``not_run`` / ``blocked`` until one exists.

A patch whose tests did not run is ``partial`` and `blocked` is set: approval is
possible only with an explicit acknowledgement that tests did not run, and the
acknowledgement is stored with the decision. The patch is never reported as
fully validated.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.diff_utils import DiffFile, diff_risk_checks


@dataclass(slots=True)
class ValidationOutcome:
    status: str
    checks: list[dict] = field(default_factory=list)
    tests_status: str = "not_run"
    tests_run: int = 0
    tests_failed: int = 0
    output: str = ""
    blocked: bool = False


def run_static_validation(
    diff: str, files: list[DiffFile], *, sandbox_available: bool
) -> ValidationOutcome:
    checks = diff_risk_checks(diff, files)
    blocked = False
    if sandbox_available:
        checks.append(
            {
                "name": "repository_tests",
                "status": "pending",
                "detail": "Queued for the isolated runner; results are recorded when it reports back.",
            }
        )
        tests_status = "queued"
        status = "queued"
    else:
        checks.append(
            {
                "name": "repository_tests",
                "status": "not_run",
                "detail": (
                    "No isolated sandbox runner is configured, so the repository's tests "
                    "were not executed. This patch is not claimed as verified."
                ),
            }
        )
        checks.append(
            {
                "name": "sandbox_validation",
                "status": "blocked",
                "detail": (
                    "Test-based validation is BLOCKED: no isolated sandbox runner is "
                    "configured. Static diff checks ran, but the change is unverified."
                ),
            }
        )
        tests_status = "not_run"
        blocked = True
        failed = any(check["status"] == "fail" for check in checks)
        status = "failed" if failed else "partial"

    if any(check["status"] == "fail" for check in checks):
        status = "failed"

    output_lines = [
        f"{check['name']}: {check['status']} — {check['detail']}" for check in checks
    ]
    return ValidationOutcome(
        status=status,
        checks=checks,
        tests_status=tests_status,
        tests_run=0,
        tests_failed=0,
        output="\n".join(output_lines),
        blocked=blocked,
    )
