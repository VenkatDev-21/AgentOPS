"""Unified diff parsing used by patch proposals and validation.

Only standard unified diffs are accepted. Refusing anything else keeps the
stored diff and the per-file statistics consistent with what an approver sees.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_DIFF_HEADER = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@")

_FORBIDDEN_PATHS = (
    ".github/workflows/",
    ".gitlab-ci.yml",
    ".circleci/",
    "Jenkinsfile",
)

_SECRET_PATTERNS = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk_live_[A-Za-z0-9]{8,}\b"),
    re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
)


class DiffParseError(ValueError):
    pass


@dataclass(slots=True)
class DiffFile:
    path: str
    change_type: str
    additions: int
    deletions: int
    diff: str


def parse_unified_diff(text: str) -> list[DiffFile]:
    if not text.strip():
        raise DiffParseError("The diff is empty.")

    blocks = _split_blocks(text)
    files: list[DiffFile] = []
    for block in blocks:
        lines = block.splitlines()
        path = _block_path(lines)
        if path is None:
            raise DiffParseError("A file block has no path header.")
        if not any(_HUNK.match(line) for line in lines):
            raise DiffParseError(f"No hunk found for '{path}'.")
        additions = sum(1 for line in lines if line.startswith("+") and not line.startswith("+++"))
        deletions = sum(1 for line in lines if line.startswith("-") and not line.startswith("---"))
        files.append(
            DiffFile(
                path=path[:500],
                change_type=_change_type(lines),
                additions=additions,
                deletions=deletions,
                diff=block.rstrip() + "\n",
            )
        )

    if not files:
        raise DiffParseError("No file changes were found in the diff.")
    if len(files) > 25:
        raise DiffParseError("A patch may change at most 25 files.")
    return files


def _split_blocks(text: str) -> list[str]:
    """Split a git-style or plain unified diff into one block per file."""
    lines = text.splitlines()
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.startswith("diff --git ") and current:
            blocks.append(current)
            current = []
        current.append(line)
    if current:
        blocks.append(current)

    if any(block and block[0].startswith("diff --git ") for block in blocks):
        return ["\n".join(block) for block in blocks]

    # Plain unified diff: a new file starts at each '--- ' pair.
    plain: list[list[str]] = []
    current = []
    for line in lines:
        if line.startswith("--- ") and any(existing.startswith("+++ ") for existing in current):
            plain.append(current)
            current = []
        current.append(line)
    if current:
        plain.append(current)
    return ["\n".join(block) for block in plain if block]


def _block_path(lines: list[str]) -> str | None:
    for line in lines:
        if line.startswith("diff --git "):
            match = _DIFF_HEADER.match(line)
            if match:
                return match.group(2).strip()
        if line.startswith("+++ "):
            candidate = line[4:].strip().split("\t")[0]
            if candidate == "/dev/null":
                continue
            return candidate.removeprefix("b/").removeprefix("a/")
    return None


def _change_type(lines: list[str]) -> str:
    for line in lines:
        if line.startswith("new file mode"):
            return "added"
        if line.startswith("deleted file mode"):
            return "deleted"
        if line.startswith("rename from"):
            return "renamed"
    return "modified"


def diff_risk_checks(diff: str, files: list[DiffFile]) -> list[dict]:
    """Deterministic checks that do not require executing any repository code."""
    checks: list[dict] = []

    checks.append({"name": "diff_parses", "status": "pass", "detail": f"{len(files)} file(s) parsed."})

    forbidden = [item.path for item in files if any(f in item.path for f in _FORBIDDEN_PATHS)]
    checks.append(
        {
            "name": "ci_configuration_untouched",
            "status": "fail" if forbidden else "pass",
            "detail": (
                f"CI configuration changes require a separate reviewed change: {', '.join(forbidden)}"
                if forbidden
                else "No CI configuration files are changed."
            ),
        }
    )

    added_secrets: list[str] = []
    for file in files:
        for line in file.diff.splitlines():
            if not line.startswith("+") or line.startswith("+++"):
                continue
            if any(pattern.search(line) for pattern in _SECRET_PATTERNS):
                added_secrets.append(file.path)
    checks.append(
        {
            "name": "no_secret_literals",
            "status": "fail" if added_secrets else "pass",
            "detail": (
                f"Possible credential literal added in: {', '.join(sorted(set(added_secrets)))}"
                if added_secrets
                else "No credential-like literals detected in added lines."
            ),
        }
    )

    oversized = len(diff) > 200_000
    checks.append(
        {
            "name": "diff_size",
            "status": "fail" if oversized else "pass",
            "detail": "Diff exceeds 200,000 characters." if oversized else f"{len(diff)} characters.",
        }
    )

    return checks
