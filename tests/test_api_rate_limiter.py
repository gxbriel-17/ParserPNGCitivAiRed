import asyncio
import unittest
from datetime import datetime, timezone
from email.utils import format_datetime
from unittest.mock import patch

import httpx

from core.api_rate_limiter import ApiRateLimiter, ApiRateLimitPaused, response_retry_seconds


class RateLimiterTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_overlap_preserves_start_spacing(self):
        starts = []
        active = peak = 0
        async def handler(request):
            nonlocal active, peak
            starts.append(asyncio.get_running_loop().time())
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.10)
            active -= 1
            return httpx.Response(200)

        limiter = ApiRateLimiter(interval=0.025, max_in_flight=3)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await asyncio.gather(*(limiter.get(client, f"https://civitai.com/api/v1/images?i={i}") for i in range(6)))
        self.assertGreater(peak, 1)
        self.assertLessEqual(peak, 3)
        self.assertTrue(all(b - a >= 0.020 for a, b in zip(starts, starts[1:])))

    async def test_pause_received_while_next_start_waits_is_respected(self):
        starts = []
        async def handler(request):
            starts.append(asyncio.get_running_loop().time())
            if len(starts) == 1:
                await asyncio.sleep(0.01)
                return httpx.Response(429, headers={"Retry-After": "0.10"})
            return httpx.Response(200)

        limiter = ApiRateLimiter(interval=0.04, max_in_flight=3)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await asyncio.gather(*(limiter.get(client, f"https://civitai.com/api/v1/images?i={i}") for i in range(2)))
        self.assertGreaterEqual(starts[1] - starts[0], 0.10)

    async def test_interval_recovers_slowly_without_shortening_retry_after(self):
        limiter = ApiRateLimiter(interval=0.6)
        await limiter.record_429({"Retry-After": "30"})
        pause = limiter.paused_until
        self.assertAlmostEqual(limiter.interval, 0.9)
        for _ in range(9):
            await limiter.record_success()
        self.assertAlmostEqual(limiter.interval, 0.9)
        await limiter.record_success()
        self.assertAlmostEqual(limiter.interval, 0.765)
        self.assertEqual(limiter.paused_until, pause)
        for _ in range(100):
            await limiter.record_success()
        self.assertEqual(limiter.interval, limiter.base_interval)
        await limiter.record_429({"Retry-After": "1"})
        self.assertEqual(limiter.success_streak, 0)

    def test_retry_headers_and_json(self):
        date = format_datetime(datetime.now(timezone.utc), usegmt=True)
        for headers, body, expected in [
            ({"Retry-After": "12", "X-Retry-After": "20"}, {"retry_after": 30}, 12),
            ({"Retry-After": date}, {}, 0),
            ({"X-Retry-After": "4"}, {}, 4),
            ({}, {"retry_after": 7}, 7),
            ({}, {}, None),
        ]:
            result = response_retry_seconds(httpx.Response(429, headers=headers, json=body))
            if expected == 0:
                self.assertLess(result, 2)
            else:
                self.assertEqual(result, expected)

    async def test_parallel_requests_recover_and_retry_same_url(self):
        calls = []
        active = 0
        peak = 0

        async def handler(request):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            calls.append(str(request.url))
            await asyncio.sleep(0)
            active -= 1
            if len(calls) == 1:
                return httpx.Response(429, headers={"Retry-After": "0.01"})
            return httpx.Response(200, json={"ok": True})

        limiter = ApiRateLimiter(interval=0)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            results = await asyncio.gather(*(limiter.get(client, f"https://civitai.com/api/v1/images?i={i}") for i in range(4)))
        self.assertEqual(peak, 1)
        self.assertEqual(len(results), 4)
        self.assertEqual(calls.count("https://civitai.com/api/v1/images?i=0"), 2)

    async def test_fallback_and_long_pause(self):
        limiter = ApiRateLimiter(interval=0, max_attempts=1)
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(429))) as client:
            with patch("core.api_rate_limiter.random.uniform", return_value=1):
                with self.assertRaises(ApiRateLimitPaused) as error:
                    await limiter.get(client, "https://civitai.com/api/v1/images?cursor=abc")
        self.assertGreaterEqual(error.exception.delay, 1)
        self.assertGreaterEqual(limiter.paused_until, asyncio.get_running_loop().time())

    async def test_global_pause_blocks_other_requests(self):
        calls = []
        async def handler(request):
            calls.append(asyncio.get_running_loop().time())
            if len(calls) == 1:
                return httpx.Response(429, headers={"Retry-After": "0.08"})
            return httpx.Response(200)
        limiter = ApiRateLimiter(interval=0)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await asyncio.gather(limiter.get(client, "https://civitai.com/api/v1/images?i=a"),
                                 limiter.get(client, "https://civitai.com/api/v1/images?i=b"))
        self.assertGreaterEqual(calls[1] - calls[0], 0.05)
