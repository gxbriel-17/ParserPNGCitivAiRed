"""Shared, single-flight limiter for API requests (CDN transfers are independent)."""
import asyncio
import math
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from core.http_security import trusted_url


class ApiRateLimitPaused(RuntimeError):
    def __init__(self, delay: float):
        self.delay = delay
        super().__init__(f"API ограничил запросы. Повторите запуск через {math.ceil(delay)} с; прогресс сохранён.")


def retry_seconds(value, *, now=None):
    if value is None or isinstance(value, bool):
        return None
    try:
        seconds = float(value)
    except (ValueError, TypeError, OverflowError):
        try:
            date = parsedate_to_datetime(str(value))
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            seconds = (date - (now or datetime.now(timezone.utc))).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def response_retry_seconds(response):
    headers = getattr(response, "headers", None) or {}
    lower_headers = {str(k).lower(): v for k, v in headers.items()}
    for name in ("retry-after", "x-retry-after"):
        delay = retry_seconds(lower_headers.get(name))
        if delay is not None:
            return delay
    try:
        body = response.json()
        return retry_seconds(body.get("retry_after")) if isinstance(body, dict) else None
    except (ValueError, TypeError, AttributeError):
        return None


class ApiRateLimiter:
    def __init__(self, interval=0.25, max_wait=60.0, max_interval=10.0, max_attempts=6, max_in_flight=1):
        self.semaphore = asyncio.Semaphore(1)
        self.in_flight = asyncio.Semaphore(max(1, min(3, max_in_flight)))
        self.base_interval = interval
        self.interval = interval
        self.max_wait = max_wait
        self.max_interval = max_interval
        self.max_attempts = max_attempts
        self.last_sent = None
        self.paused_until = 0.0
        self.rate_hits = 0
        self.success_streak = 0

    @staticmethod
    def parse_retry_after(headers, body=None, now_wall=None):
        now = datetime.fromtimestamp(now_wall, timezone.utc) if now_wall is not None else None
        headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        for value in (headers.get("retry-after"), headers.get("x-retry-after"),
                      body.get("retry_after") if isinstance(body, dict) else None):
            delay = retry_seconds(value, now=now)
            if delay is not None:
                return delay
        return None

    @property
    def min_interval(self):
        return self.interval

    @property
    def _consecutive_429(self):
        return self.rate_hits

    async def record_success(self):
        self.rate_hits = 0
        self.success_streak += 1
        if self.success_streak >= 10:
            self.interval = max(self.base_interval, self.interval * 0.85)
            self.success_streak = 0

    async def record_429(self, headers=None, body=None):
        self.rate_hits += 1
        self.success_streak = 0
        self.interval = min(self.max_interval, self.interval * 1.5)
        delay = self.parse_retry_after(headers, body)
        if delay is None:
            delay = min(self.max_wait, 2 ** min(self.rate_hits - 1, 6)) * random.uniform(1, 1.2)
        self.paused_until = max(self.paused_until, asyncio.get_running_loop().time() + delay)
        return delay

    async def acquire(self):
        async with self.semaphore:
            await self._wait_for_slot()

    async def _wait_for_slot(self):
        loop = asyncio.get_running_loop()
        # A response may extend the global pause while this caller sleeps.
        while True:
            now = loop.time()
            remaining_pause = self.paused_until - now
            if remaining_pause > self.max_wait:
                raise ApiRateLimitPaused(remaining_pause)
            delay = max(remaining_pause, self.last_sent + self.interval - now if self.last_sent is not None else 0)
            if delay <= 0:
                break
            await asyncio.sleep(delay)
        self.last_sent = loop.time()

    async def get(self, client, url, **kwargs):
        if not trusted_url(str(url), "api"):
            raise ValueError("Untrusted Civitai API URL")
        kwargs["follow_redirects"] = False
        for attempt in range(self.max_attempts):
            response = await self._get_once(client, url, **kwargs)
            if response.status_code != 429:
                return response
            if attempt == self.max_attempts - 1:
                raise ApiRateLimitPaused(max(0.0, self.paused_until - asyncio.get_running_loop().time()))

    async def _get_once(self, client, url, **kwargs):
        loop = asyncio.get_running_loop()
        async with self.in_flight:
            async with self.semaphore:
                await self._wait_for_slot()
            response = await client.get(url, **kwargs)
            if response.status_code == 429:
                try:
                    body = response.json()
                except ValueError:
                    body = None
                delay = await self.record_429(response.headers, body)
                if delay > self.max_wait:
                    raise ApiRateLimitPaused(delay)
            elif 200 <= response.status_code < 300:
                await self.record_success()
            return response
