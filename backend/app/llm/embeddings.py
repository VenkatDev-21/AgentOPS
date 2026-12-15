"""Deterministic text embeddings for RAG.

Production would call a hosted embedding model. This build ships a local
hashing embedder so the knowledge base works offline, in tests and without an
API key. It is a real (if simple) vector-space model: token counts are hashed
into 384 dimensions with signed buckets, damped by ``1 + log(tf)`` and L2
normalised, so cosine similarity behaves as expected.

The abstraction allows swapping in a provider embedder without touching the
retrieval code: anything implementing ``embed(str) -> list[float]`` works.
"""

from __future__ import annotations

import hashlib
import math
import re

EMBEDDING_DIM = 384
MODEL_NAME = "local-hashing-v1"

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_\-./:]{1,40}")
_STOPWORDS = frozenset(
    """a an and are as at be by for from has have if in into is it its of on or that
    the their then there these this to was were will with not no but we you your our""".split()
)


def _bucket(token: str, salt: str) -> tuple[int, float]:
    digest = hashlib.blake2b(f"{salt}:{token}".encode(), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    index = value % EMBEDDING_DIM
    sign = 1.0 if (value >> 63) & 1 else -1.0
    return index, sign


def embed(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIM
    counts: dict[str, int] = {}
    for token in _TOKEN_RE.findall(text.lower()):
        if token in _STOPWORDS or len(token) < 2:
            continue
        counts[token] = counts.get(token, 0) + 1
    for token, count in counts.items():
        weight = 1.0 + math.log(count)
        for salt in ("a", "b"):
            index, sign = _bucket(token, salt)
            vector[index] += sign * weight
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [round(value / norm, 6) for value in vector]


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True))


__all__ = ["EMBEDDING_DIM", "MODEL_NAME", "cosine", "embed"]
