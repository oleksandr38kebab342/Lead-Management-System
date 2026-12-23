"""Unit tests for rate limiter."""


from fakeredis import FakeAsyncRedis, FakeServer

from app.core.rate_limiter import RateLimiter, SlidingWindowRateLimiter, parse_rate


class TestSlidingWindowRateLimiter:
    def test_allows_within_limit(self):
        limiter = SlidingWindowRateLimiter()
        for _ in range(5):
            assert limiter.is_allowed("key1", limit=5, window_seconds=60) is True

    def test_blocks_over_limit(self):
        limiter = SlidingWindowRateLimiter()
        for _ in range(5):
            limiter.is_allowed("key2", limit=5, window_seconds=60)
        assert limiter.is_allowed("key2", limit=5, window_seconds=60) is False

    def test_different_keys_independent(self):
        limiter = SlidingWindowRateLimiter()
        for _ in range(5):
            limiter.is_allowed("key_a", limit=5, window_seconds=60)
        # key_a is exhausted
        assert limiter.is_allowed("key_a", limit=5, window_seconds=60) is False
        # key_b still has capacity
        assert limiter.is_allowed("key_b", limit=5, window_seconds=60) is True

    def test_reset_clears_all(self):
        limiter = SlidingWindowRateLimiter()
        for _ in range(5):
            limiter.is_allowed("key3", limit=5, window_seconds=60)
        assert limiter.is_allowed("key3", limit=5, window_seconds=60) is False
        limiter.reset()
        assert limiter.is_allowed("key3", limit=5, window_seconds=60) is True


class TestRedisRateLimiter:
    async def test_counts_are_shared_between_instances(self):
        redis = FakeAsyncRedis()
        first, second = RateLimiter(redis), RateLimiter(redis)
        assert await first.is_allowed("k", limit=2, window_seconds=60)
        assert await second.is_allowed("k", limit=2, window_seconds=60)
        assert not await first.is_allowed("k", limit=2, window_seconds=60)
        assert await first.is_allowed("other", limit=2, window_seconds=60)

    async def test_window_slides_and_rejections_do_not_extend_it(self, monkeypatch):
        now = [1000.0]
        monkeypatch.setattr("app.core.rate_limiter.time.time", lambda: now[0])
        redis = FakeAsyncRedis()
        limiter = RateLimiter(redis)
        assert await limiter.is_allowed("k", limit=1, window_seconds=60)
        now[0] += 30
        assert not await limiter.is_allowed("k", limit=1, window_seconds=60)
        assert await redis.zcard("k") == 1
        now[0] += 31
        assert await limiter.is_allowed("k", limit=1, window_seconds=60)

    async def test_falls_back_to_memory_when_redis_is_down(self):
        server = FakeServer()
        server.connected = False
        limiter = RateLimiter(FakeAsyncRedis(server=server))
        assert await limiter.is_allowed("k", limit=1, window_seconds=60)
        assert not await limiter.is_allowed("k", limit=1, window_seconds=60)


def test_parse_rate():
    assert parse_rate("10/minute") == (10, 60)
    assert parse_rate("2/second") == (2, 1)
