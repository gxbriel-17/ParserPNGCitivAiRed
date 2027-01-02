"""Adaptive CDN concurrency, independent of the API rate limiter."""
import asyncio
from contextlib import asynccontextmanager
from time import monotonic


class CdnConcurrency:
    def __init__(self, maximum, adaptive=False):
        self.maximum = max(1, int(maximum))
        self.adaptive = adaptive
        self.limit = min(4, self.maximum) if adaptive else self.maximum
        self.active = 0
        self.successes = 0
        self.failures = 0
        self.streak = 0
        self.paused_until = 0.0
        self.condition = asyncio.Condition()

    @asynccontextmanager
    async def slot(self):
        async with self.condition:
            while self.active >= self.limit or monotonic() < self.paused_until:
                delay = self.paused_until - monotonic()
                if delay > 0:
                    try:
                        await asyncio.wait_for(self.condition.wait(), timeout=delay)
                    except TimeoutError:
                        pass
                else:
                    await self.condition.wait()
            self.active += 1
        try:
            yield
        finally:
            async with self.condition:
                self.active -= 1
                self.condition.notify_all()

    def snapshot(self):
        return {"workers": self.limit, "active": self.active, "successes": self.successes,
                "failures": self.failures, "pause_seconds": max(0, round(self.paused_until - monotonic()))}

    async def success(self):
        self.successes += 1
        if not self.adaptive:
            return
        async with self.condition:
            self.streak += 1
            if self.streak >= 12:
                self.limit = min(self.maximum, self.limit + 1)
                self.streak = 0
                self.condition.notify_all()

    async def failure(self, retry_after=None):
        self.failures += 1
        if not self.adaptive:
            return
        async with self.condition:
            self.limit = max(1, self.limit // 2)
            self.streak = 0
            if retry_after is not None:
                self.paused_until = max(self.paused_until, monotonic() + max(0, retry_after))
            self.condition.notify_all()
