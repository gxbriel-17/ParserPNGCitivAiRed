from __future__ import annotations

import asyncio
import unittest

from core.adaptive_cdn import AdaptiveCdnController


class AdaptiveCdnTests(unittest.IsolatedAsyncioTestCase):
    def test_auto_mode_scales_down_on_429_and_recovers_on_stable_successes(self):
        ctrl = AdaptiveCdnController(auto_mode=True, initial_workers=4, min_workers=1, max_workers=8, step_up_streak=4)
        self.assertEqual(ctrl.current_workers, 4)

        # Sustained successes with improving throughput scale up 4 -> 5
        for _ in range(4):
            ctrl.record_success(100_000, 0.5)
        self.assertEqual(ctrl.current_workers, 5)

        # 429 + Retry-After halves 5 -> 2 and records pause + rate limit
        ctrl.record_failure(status_code=429, retry_after_sec=1.5, is_retry=True)
        self.assertEqual(ctrl.current_workers, 2)
        snap = ctrl.snapshot()
        self.assertEqual(snap.rate_limit_count, 1)
        self.assertEqual(snap.pause_count, 1)
        self.assertEqual(snap.retry_count, 1)

        # Recover cleanly 2 -> 3
        for _ in range(4):
            ctrl.record_success(120_000, 0.4)
        self.assertEqual(ctrl.current_workers, 3)

    def test_manual_mode_keeps_fixed_workers(self):
        ctrl = AdaptiveCdnController(auto_mode=False, initial_workers=5, step_up_streak=2)
        for _ in range(6):
            ctrl.record_success(100_000, 0.5)
        ctrl.record_failure(status_code=503)
        self.assertEqual(ctrl.current_workers, 5)

    async def test_acquire_release_respects_dynamic_limit(self):
        ctrl = AdaptiveCdnController(auto_mode=True, initial_workers=2)
        await ctrl.acquire()
        await ctrl.acquire()
        acquired_third = False

        async def waiter():
            nonlocal acquired_third
            await ctrl.acquire()
            acquired_third = True
            await ctrl.release()

        task = asyncio.create_task(waiter())
        await asyncio.sleep(0.02)
        self.assertFalse(acquired_third)
        await ctrl.release()
        await task
        self.assertTrue(acquired_third)
        await ctrl.release()


if __name__ == "__main__":
    unittest.main()
