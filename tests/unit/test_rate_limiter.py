"""Unit tests for rate limiter."""

import pytest

from app.core.rate_limiter import SlidingWindowRateLimiter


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
