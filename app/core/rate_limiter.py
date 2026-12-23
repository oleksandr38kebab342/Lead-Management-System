"""Sliding window rate limiting: shared counters in Redis, in-memory fallback."""

import time
import uuid
from collections import defaultdict
from threading import Lock

from fastapi import HTTPException, Request, status
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_PERIODS = {"second": 1, "minute": 60, "hour": 3600}


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding window. Counters are per process."""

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


class RateLimiter:
    """Sliding window stored in a Redis sorted set.

    If Redis is not configured or fails, requests are counted in memory instead,
    so limits stay enforced per process. After a failure Redis is not retried for
    `retry_after` seconds, to avoid adding a timeout to every request.
    """

    def __init__(self, redis: Redis | None, retry_after: float = 30.0) -> None:
        self.redis = redis
        self.memory = SlidingWindowRateLimiter()
        self.retry_after = retry_after
        self._skip_redis_until = 0.0

    async def is_allowed(self, key: str, limit: int, window_seconds: int) -> bool:
        if self.redis is not None and time.monotonic() >= self._skip_redis_until:
            try:
                return await self._is_allowed_redis(key, limit, window_seconds)
            except (RedisError, OSError) as exc:
                self._skip_redis_until = time.monotonic() + self.retry_after
                logger.warning("rate_limiter_redis_unavailable", error=str(exc))
        return self.memory.is_allowed(key, limit, window_seconds)

    async def _is_allowed_redis(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.time()
        member = uuid.uuid4().hex
        # MULTI/EXEC: concurrent requests each see a count that includes the others.
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, 0, now - window_seconds)
            pipe.zadd(key, {member: now})
            pipe.zcard(key)
            pipe.expire(key, window_seconds)
            _, _, count, _ = await pipe.execute()
        if count > limit:
            await self.redis.zrem(key, member)  # rejected requests do not use up the window
            return False
        return True

    async def close(self) -> None:
        if self.redis is not None:
            await self.redis.aclose()


def _build_limiter() -> RateLimiter:
    url = get_settings().REDIS_URL
    if not url:
        return RateLimiter(None)
    client = Redis.from_url(
        url, socket_connect_timeout=0.5, socket_timeout=0.5, retry=Retry(NoBackoff(), 0)
    )
    return RateLimiter(client)


_limiter: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = _build_limiter()
    return _limiter


def set_rate_limiter(limiter: RateLimiter | None) -> None:
    """Replace the shared limiter; None rebuilds it from settings on next use."""
    global _limiter
    _limiter = limiter


def parse_rate(rate: str) -> tuple[int, int]:
    """Turn '10/minute' into (10, 60)."""
    count, _, period = rate.partition("/")
    return int(count), _PERIODS[period]


def rate_limit(setting: str):
    """FastAPI dependency limiting requests per client IP and route.

    Args:
        setting: Name of a setting holding a rate such as "10/minute".

    Usage:
        @router.post("/endpoint", dependencies=[Depends(rate_limit("RATE_LIMIT_LOGIN"))])
    """

    async def _check(request: Request) -> None:
        limit, window = parse_rate(getattr(get_settings(), setting))
        client_ip = request.client.host if request.client else "unknown"
        # The route template, not the URL: otherwise every lead id gets its own quota.
        route = request.scope.get("route")
        path = getattr(route, "path", request.url.path)
        key = f"rl:{client_ip}:{path}"

        if not await get_rate_limiter().is_allowed(key, limit, window):
            logger.warning(
                "rate_limit_exceeded",
                client_ip=client_ip,
                path=path,
                limit=limit,
                window=window,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Max {limit} requests per {window}s.",
                headers={"Retry-After": str(window)},
            )

    return _check
