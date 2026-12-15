"""Rate limiting with pluggable backends (audit finding F4).

``rate_limit_backend`` selects where the counters live:

* ``memory`` (default) — per-process sliding window, right for single-process
  deployments and tests. Documented limitation: counters are not shared across
  worker processes or instances.
* ``redis`` — sliding window on a Redis ZSET, shared by every process and
  instance. If Redis cannot be reached the request is allowed and a warning is
  logged: losing the limiter for a moment is preferable to locking every user
  out of the deployment.

Login limiting uses two keys so an office behind shared NAT cannot be locked
out by a single attacker: a strict per-IP+account window stops brute force on
one account, and a much higher coarse per-IP window caps the blast radius.
"""

from __future__ import annotations

import ipaddress
import threading
import time
from collections import defaultdict, deque
from typing import Protocol

from fastapi import Request

from app.core.config import settings
from app.core.errors import RateLimitError
from app.core.logging import get_logger

logger = get_logger(__name__)

# Login windows: brute-force stop per account, shared-NAT headroom per IP.
_LOGIN_ACCOUNT_LIMIT = 10
_LOGIN_ACCOUNT_WINDOW = 60
_LOGIN_IP_LIMIT = 60
_LOGIN_IP_WINDOW = 60


class RateLimitBackend(Protocol):
    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]: ...

    def reset(self, key: str) -> None: ...


class MemoryBackend:
    """Per-process sliding window. Counters die with the process."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_cleanup = time.monotonic()

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        """Record a hit. Returns ``(allowed, retry_after_seconds)``."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = max(1, int(window_seconds - (now - hits[0])))
                return False, retry_after
            hits.append(now)
            self._cleanup(now, window_seconds)
            return True, 0

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def _cleanup(self, now: float, window_seconds: int) -> None:
        """Drop idle keys occasionally so memory does not grow forever."""
        if now - self._last_cleanup < window_seconds * 5:
            return
        self._last_cleanup = now
        stale = [
            key
            for key, hits in self._hits.items()
            if not hits or hits[-1] <= now - window_seconds
        ]
        for key in stale:
            self._hits.pop(key, None)


class RedisBackend:
    """Sliding window on a Redis ZSET, shared across processes and instances."""

    def __init__(self, url: str) -> None:
        import redis  # imported lazily: only needed when the backend is selected

        self._client = redis.Redis.from_url(url, decode_responses=True)

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        now = time.time()
        window_key = f"rl:{key}"
        try:
            pipe = self._client.pipeline()
            pipe.zremrangebyscore(window_key, 0, now - window_seconds)
            pipe.zcard(window_key)
            count = pipe.execute()[1]
            if count >= limit:
                oldest = self._client.zrange(window_key, 0, 0, withscores=True)
                retry_after = (
                    max(1, int(window_seconds - (now - oldest[0][1]))) if oldest else window_seconds
                )
                return False, retry_after
            # Only successful checks consume budget; rejected attempts do not
            # extend the window indefinitely.
            self._client.zadd(window_key, {f"{now:.6f}": now})
            self._client.expire(window_key, window_seconds + 1)
            return True, 0
        except Exception as exc:  # redis.RedisError and connection failures
            logger.warning(
                "rate_limit_backend_unavailable",
                extra={"ctx": {"error": str(exc)[:200]}},
            )
            return True, 0

    def reset(self, key: str) -> None:
        try:
            self._client.delete(f"rl:{key}")
        except Exception:  # pragma: no cover - best effort cleanup
            pass


_memory_backend = MemoryBackend()
# Kept as ``limiter`` for backwards compatibility (tests clear ``_hits``).
limiter = _memory_backend
_backend: RateLimitBackend | None = None


def get_backend() -> RateLimitBackend:
    """The configured backend: Redis when selected and configured, else memory."""
    global _backend
    if _backend is None:
        if settings.rate_limit_backend == "redis":
            if settings.redis_url:
                try:
                    _backend = RedisBackend(settings.redis_url)
                except ImportError:
                    # Selecting Redis without the client installed must not break
                    # every rate-limited request; degrade like an unreachable server.
                    logger.warning(
                        "rate_limit_redis_client_missing",
                        extra={"ctx": {"fallback": "memory"}},
                    )
                    _backend = _memory_backend
            else:
                logger.warning(
                    "rate_limit_redis_selected_without_url",
                    extra={"ctx": {"fallback": "memory"}},
                )
                _backend = _memory_backend
        else:
            _backend = _memory_backend
    return _backend


def set_backend(backend: RateLimitBackend | None) -> None:
    """Override the backend selection (tests inject shared counters here)."""
    global _backend
    _backend = backend


def client_ip(request: Request) -> str:
    """Best-effort client address from the proxy chain.

    ``X-Forwarded-For`` is a client-writable header: a caller can prepend any
    address it likes and the proxies after it merely append. Reading the first
    hop therefore lets a caller rotate identities and walk past the login
    window, so the hop chosen is the *last* one -- the address appended by the
    closest proxy, which is the only hop the edge actually vouches for.

    ``client_ip_hop`` flips to the first hop only for a proxy that overwrites
    the header outright (this repository's nginx does, leaving a single hop, so
    both settings agree). Values are validated as IP literals: a header that
    does not parse falls back to the transport peer instead of poisoning the
    rate-limit key or an audit row with attacker-controlled text.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        candidate = hops[0] if settings.client_ip_hop == "first" else hops[-1]
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            logger.warning(
                "forwarded_for_unparsable",
                extra={"ctx": {"hop": candidate[:45]}},
            )
    return request.client.host if request.client else "unknown"


def rate_limit(scope: str, limit: int, window_seconds: int = 60):
    """Dependency factory: ``Depends(rate_limit("register", 5, 300))``."""

    async def _dependency(request: Request) -> None:
        key = f"{scope}:{client_ip(request)}"
        allowed, retry_after = get_backend().check(key, limit, window_seconds)
        if not allowed:
            raise RateLimitError(
                "Too many requests. Please wait before trying again.",
                details={"retry_after_seconds": retry_after},
            )

    return _dependency


async def login_rate_limit(request: Request) -> None:
    """Dual-key login limiting (finding F4).

    The strict per-IP+account window stops brute force against one account
    while the coarse per-IP window keeps an office behind shared NAT usable.
    """
    ip = client_ip(request)
    email = ""
    try:
        payload = await request.json()
        if isinstance(payload, dict):
            email = str(payload.get("email") or "").strip().lower()
    except ValueError:
        email = ""

    backend = get_backend()
    if email:
        allowed, retry_after = backend.check(
            f"login:{ip}:{email}", _LOGIN_ACCOUNT_LIMIT, _LOGIN_ACCOUNT_WINDOW
        )
        if not allowed:
            raise RateLimitError(
                "Too many login attempts for this account. Please wait before trying again.",
                details={"retry_after_seconds": retry_after},
            )
    allowed, retry_after = backend.check(f"login:{ip}", _LOGIN_IP_LIMIT, _LOGIN_IP_WINDOW)
    if not allowed:
        raise RateLimitError(
            "Too many login attempts from this address. Please wait before trying again.",
            details={"retry_after_seconds": retry_after},
        )
