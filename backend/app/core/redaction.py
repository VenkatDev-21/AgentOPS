"""Secret redaction for uploaded logs and agent prompts.

Redaction runs *before* persistence: a credential that appears in a log line
never reaches the database, the search index or an LLM prompt. Each pattern is
deliberately narrow to avoid destroying useful diagnostics.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private_key",
        re.compile(r"-----BEGIN[ A-Z]*PRIVATE KEY-----.*?-----END[ A-Z]*PRIVATE KEY-----", re.S),
    ),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("aws_secret", re.compile(r"(?i)\baws_secret_access_key\b\s*[=:]\s*\S+")),
    (
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    ),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{12,}")),
    # Provider-shaped tokens are recognisable on their own, without an
    # assignment, so they are matched before the keyword rule below.
    ("stripe_key", re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9_]{8,}")),
    # OpenAI keys use a hyphen (sk-..., sk-proj-..., sk-svcacct-...), so the
    # underscore-based stripe pattern above cannot match them. The long body
    # keeps this from firing on short hyphenated class names like sk-button-x.
    ("openai_key", re.compile(r"\bsk-(?:proj-|svcacct-|admin-)[A-Za-z0-9_-]{20,}")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{32,}")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    # Google API keys (Gemini included) are 39 characters starting with AIza.
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    # Vertex express-mode keys (also accepted by the Gemini API) start with
    # "AQ." and are ~53 characters, so the AIza pattern above cannot catch them.
    ("google_express_key", re.compile(r"\bAQ\.[A-Za-z0-9_-]{20,}")),
    (
        "credential",
        # ``token``/``secret``/
        # ``key`` compounds are listed explicitly because a bare ``\bsecret\b``
        # cannot match ``client_secret`` (``_`` is a word character).
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|secret|token"
            r"|api[_-]?key|api[_-]?token|auth[_-]?token|access[_-]?token"
            r"|access[_-]?key|secret[_-]?key|client[_-]?secret|private[_-]?key"
            r"|authorization)"
            r"\b\s*[=:]\s*(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
        ),
    ),
    ("card_number", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
]

_MARKER = "[REDACTED:{kind}]"


@dataclass
class RedactionResult:
    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def redact(text: str) -> RedactionResult:
    """Replace detected secrets, returning the safe text and per-kind counts."""
    if not text:
        return RedactionResult(text=text)
    result = text
    counts: dict[str, int] = {}
    for kind, pattern in _PATTERNS:
        result, hits = pattern.subn(_MARKER.format(kind=kind), result)
        if hits:
            counts[kind] = counts.get(kind, 0) + hits
    return RedactionResult(text=result, counts=counts)


def redact_mapping(value: object) -> tuple[object, dict[str, int]]:
    """Recursively redact strings inside dicts/lists (JSON log payloads)."""
    counts: dict[str, int] = {}

    def _walk(item: object) -> object:
        if isinstance(item, str):
            outcome = redact(item)
            for kind, number in outcome.counts.items():
                counts[kind] = counts.get(kind, 0) + number
            return outcome.text
        if isinstance(item, dict):
            return {key: _walk(val) for key, val in item.items()}
        if isinstance(item, list):
            return [_walk(entry) for entry in item]
        return item

    return _walk(value), counts


def merge_counts(into: dict[str, int], extra: dict[str, int]) -> None:
    for kind, number in extra.items():
        into[kind] = into.get(kind, 0) + number
