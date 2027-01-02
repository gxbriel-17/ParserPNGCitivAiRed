"""Adaptive CDN download concurrency controller and local diagnostics (Issue #21)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time


@dataclass(frozen=True)
class CdnDiagnostics:
    auto_mode: bool
    current_workers: int
    min_workers: int
    max_workers: int
    success_count: int
    error_count: int
    rate_limit_count: int
    retry_count: int
    pause_count: int
    bytes_downloaded: int
    avg_bytes_per_sec: float


class AdaptiveCdnController:
    """Conservative AIMD concurrency controller for CDN image downloads (never alters API rate)."""

    def __init__(
        self,
        *,
        auto_mode: bool = False,
        initial_workers: int = 4,
        min_workers: int = 1,
        max_workers: int = 16,
        step_up_streak: int = 12,
    ) -> None:
        self.min_workers = max(1, int(min_workers))
        self.max_workers = max(self.min_workers, min(16, int(max_workers)))
        self.auto_mode = bool(auto_mode)
        start = min(self.max_workers, max(self.min_workers, int(initial_workers)))
        self.current_workers = start
        self.step_up_streak = max(2, int(step_up_streak))

        self._streak = 0
        self._last_level_throughput = 0.0
        self._window_bytes = 0
        self._window_sec = 0.0
        self._paused_until = 0.0

        self.success_count = 0
        self.error_count = 0
        self.rate_limit_count = 0
        self.retry_count = 0
        self.pause_count = 0
        self.bytes_downloaded = 0
        self.total_elapsed_sec = 0.0

        self._cond: asyncio.Condition | None = None
        self._in_flight = 0

    def _get_cond(self) -> asyncio.Condition:
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    async def acquire(self) -> None:
        """Wait for cooldown pause (e.g. Retry-After) and an available CDN worker slot."""
        while True:
            now = time.monotonic()
            if now < self._paused_until:
                await asyncio.sleep(min(self._paused_until - now, 5.0))
                continue
            cond = self._get_cond()
            async with cond:
                if self._in_flight < self.current_workers and time.monotonic() >= self._paused_until:
                    self._in_flight += 1
                    return
                await cond.wait()

    async def release(self) -> None:
        cond = self._get_cond()
        async with cond:
            self._in_flight = max(0, self._in_flight - 1)
            cond.notify_all()

    def record_success(self, byte_count: int, elapsed_sec: float) -> int:
        """Record one clean CDN download; may step up concurrency if auto_mode and throughput gains."""
        self.success_count += 1
        self.bytes_downloaded += max(0, int(byte_count))
        dt = max(0.001, float(elapsed_sec))
        self.total_elapsed_sec += dt
        self._window_bytes += max(0, int(byte_count))
        self._window_sec += dt
        self._streak += 1

        if self.auto_mode and self._streak >= self.step_up_streak:
            current_tp = self._window_bytes / max(0.001, self._window_sec)
            if self.current_workers < self.max_workers and (
                self._last_level_throughput <= 0.0 or current_tp >= self._last_level_throughput * 1.02
            ):
                self._last_level_throughput = current_tp
                self.current_workers += 1
            self._streak = 0
            self._window_bytes = 0
            self._window_sec = 0.0
        return self.current_workers

    def record_failure(
        self,
        *,
        status_code: int | None = None,
        retry_after_sec: float | None = None,
        is_retry: bool = False,
    ) -> int:
        """Record a CDN error/429/timeout, halve auto concurrency, and set bounded cooldown."""
        self.error_count += 1
        if is_retry:
            self.retry_count += 1
        if status_code == 429:
            self.rate_limit_count += 1
        self._streak = 0
        self._window_bytes = 0
        self._window_sec = 0.0
        if retry_after_sec and retry_after_sec > 0:
            self._paused_until = max(self._paused_until, time.monotonic() + float(retry_after_sec))
            self.pause_count += 1
        if self.auto_mode and self.current_workers > self.min_workers:
            self.current_workers = max(self.min_workers, self.current_workers // 2)
            self._last_level_throughput = 0.0
        return self.current_workers

    def snapshot(self) -> CdnDiagnostics:
        avg_tp = self.bytes_downloaded / self.total_elapsed_sec if self.total_elapsed_sec > 0 else 0.0
        return CdnDiagnostics(
            auto_mode=self.auto_mode,
            current_workers=self.current_workers,
            min_workers=self.min_workers,
            max_workers=self.max_workers,
            success_count=self.success_count,
            error_count=self.error_count,
            rate_limit_count=self.rate_limit_count,
            retry_count=self.retry_count,
            pause_count=self.pause_count,
            bytes_downloaded=self.bytes_downloaded,
            avg_bytes_per_sec=avg_tp,
        )
