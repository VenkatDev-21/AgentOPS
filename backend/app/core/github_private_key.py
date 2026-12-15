"""Normalization and validation for GitHub App private keys.

Deployment platforms often store PEM values as a single line with escaped
``\\n`` sequences, quoted JSON strings, CRLF line endings, or whitespace
collapsed onto one line. PyJWT and cryptography need a normal PEM block, so
those common encodings are canonicalized here. Key material is never logged or
returned in an error message.
"""

from __future__ import annotations

import re
from functools import lru_cache

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

_PEM_BLOCK = re.compile(
    r"-----BEGIN (RSA PRIVATE KEY|PRIVATE KEY)-----(.*?)-----END \1-----",
    re.DOTALL,
)
_BASE64_BODY = re.compile(r"[A-Za-z0-9+/=]+")
_ESCAPED_NEWLINE = re.compile(r"\\+r\\+n|\\+n|\\+r")


def _strip_wrapping_quotes(value: str) -> str:
    for _ in range(2):
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        else:
            break
    return value


def normalize_github_private_key(value: str | None) -> str:
    """Return canonical PEM text for the supported GitHub App key formats."""
    if not value:
        return ""

    text = value.replace("\ufeff", "").strip()
    text = _strip_wrapping_quotes(text)
    text = _ESCAPED_NEWLINE.sub("\n", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()

    match = _PEM_BLOCK.search(text)
    if match is None:
        return text

    label, body = match.group(1), match.group(2)
    compact = re.sub(r"\s+", "", body)
    if not compact or not _BASE64_BODY.fullmatch(compact):
        return text

    lines = [compact[index : index + 64] for index in range(0, len(compact), 64)]
    return (
        f"-----BEGIN {label}-----\n"
        + "\n".join(lines)
        + f"\n-----END {label}-----\n"
    )


@lru_cache(maxsize=8)
def is_valid_github_private_key(value: str | None) -> bool:
    """True only when the value parses as an RSA private key for RS256."""
    normalized = normalize_github_private_key(value)
    if not normalized:
        return False
    try:
        key = serialization.load_pem_private_key(
            normalized.encode("utf-8"), password=None
        )
    except (TypeError, ValueError):
        return False
    return isinstance(key, rsa.RSAPrivateKey)
