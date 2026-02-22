"""Rate limiting implementation with in-memory sliding window (Redis-upgradeable)."""

import time
from collections import defaultdict
from threading import Lock

from fastapi import HTTPException, Request, status

from app.core.logging import get_logger

logger = get_logger(__name__)


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding window rate limiter.

    For production with multiple workers, swap to Redis-backed implementation.
    """

    def __init__(self) -> None:
        self._requests: dict[str, list[float]] = defaultdict(list)
        self._lock = Lock()

    def is_allowed(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.time()
        cutoff = now - window_seconds

        with self._lock:
            self._requests[key] = [t for t in self._requests[key] if t > cutoff]
            if len(self._requests[key]) >= limit:
                return False
            self._requests[key].append(now)
            return True

    def reset(self) -> None:
        """Clear all rate limit state (useful for tests)."""
        with self._lock:
            self._requests.clear()


_limiter = SlidingWindowRateLimiter()


def get_rate_limiter() -> SlidingWindowRateLimiter:
    return _limiter


def rate_limit(limit: int = 10, window: int = 60):
    """FastAPI dependency for rate limiting.

    Args:
        limit: Maximum number of requests per window.
        window: Time window in seconds.

    Usage:
        @router.post("/endpoint", dependencies=[Depends(rate_limit(10, 60))])
    """

    async def _check(request: Request) -> None:
        client_ip = request.client.host if request.client else "unknown"
        key = f"rl:{client_ip}:{request.url.path}"

        if not _limiter.is_allowed(key, limit, window):
            logger.warning(
                "rate_limit_exceeded",
                client_ip=client_ip,
                path=str(request.url.path),
                limit=limit,
                window=window,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Max {limit} requests per {window}s.",
            )

    return _check
