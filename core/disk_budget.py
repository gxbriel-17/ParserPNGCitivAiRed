"""Bound concurrent writes on each destination volume."""
from __future__ import annotations

import errno
import os
import shutil
import sqlite3
import threading
from contextlib import closing
from contextlib import contextmanager
from pathlib import Path

RESERVE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_BYTES = 512 * 1024 * 1024
MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024


class DiskSpaceError(OSError):
    def __init__(self, message="Недостаточно свободного места"):
        super().__init__(errno.ENOSPC, message)


def is_disk_full(error: OSError) -> bool:
    return error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)) or getattr(error, "winerror", None) in (39, 112)


class DiskBudget:
    def __init__(self, reserve=RESERVE_BYTES):
        self.reserve = reserve
        self._lock = threading.Lock()
        self._pending = {}

    @contextmanager
    def allocation(self, folder: Path, expected: int):
        volume = os.stat(folder).st_dev
        token = object()
        with self._lock:
            free = shutil.disk_usage(folder).free
            outstanding = sum(size for dev, size in self._pending.values() if dev == volume)
            if free < self.reserve + outstanding + max(0, expected):
                raise DiskSpaceError()
            self._pending[token] = (volume, max(0, expected))
        try:
            yield
        finally:
            with self._lock:
                self._pending.pop(token, None)

    def check_write(self, folder: Path, size: int):
        with self._lock:
            if shutil.disk_usage(folder).free < self.reserve + size:
                raise DiskSpaceError()


def estimate_space(folder: Path, primary: int, workers: int, zip_enabled: bool, database: Path) -> dict:
    """Estimate from recent tracked file sizes. Carousel size remains unknown."""
    existing = folder.expanduser().absolute()
    while not existing.exists() and existing.parent != existing:
        existing = existing.parent
    free = shutil.disk_usage(existing).free
    sizes = []
    if database.is_file():
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for (raw,) in db.execute("SELECT path FROM tracked_images WHERE path IS NOT NULL "
                                     "ORDER BY download_date DESC LIMIT 100"):
                try:
                    path = Path(raw)
                    if path.is_file():
                        sizes.append(path.stat().st_size)
                except OSError:
                    continue
    average = sum(sizes) // len(sizes) if sizes else None
    return {"free": free, "sample": len(sizes), "primary": average * primary if average and primary else None,
            "temporary": average * workers if average else None,
            "zip": average * primary if average and primary and zip_enabled else None,
            "carousels": None}
