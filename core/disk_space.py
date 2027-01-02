"""Disk space forecasting, concurrent write reservation, and filesystem error classification."""
from __future__ import annotations

import errno
import os
import shutil
import statistics
import threading
from pathlib import Path

DEFAULT_SAFETY_RESERVE_BYTES = 256 * 1024 * 1024  # 256 MiB
DEFAULT_MAX_RESPONSE_BYTES = 256 * 1024 * 1024  # 256 MiB per file
DEFAULT_ESTIMATED_FILE_BYTES = 2 * 1024 * 1024  # 2 MiB fallback when no samples exist
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}


class DiskSpacePausedError(RuntimeError):
    """Raised when disk capacity is exhausted so downloads pause safely without losing progress."""


def existing_volume_root(path: Path) -> Path:
    """Return the nearest existing ancestor directory for disk usage queries."""
    current = Path(path).expanduser()
    try:
        current = current.resolve(strict=False)
    except OSError:
        pass
    while not current.exists():
        parent = current.parent
        if parent == current:
            break
        current = parent
    return current


def free_bytes(path: Path) -> int:
    """Return available free bytes on the volume hosting *path*."""
    target = existing_volume_root(path)
    return int(shutil.disk_usage(target).free)


def is_enospc(exc: BaseException) -> bool:
    """Return True if *exc* represents an out-of-disk-space OS error."""
    if not isinstance(exc, OSError):
        return False
    if getattr(exc, "errno", None) == errno.ENOSPC:
        return True
    if getattr(exc, "winerror", None) in {39, 112}:
        return True
    return False


def classify_fs_error(exc: OSError, path: str | Path = "") -> tuple[str, str]:
    """Classify an OSError into a stable machine code and clear Russian status message."""
    if is_enospc(exc):
        return "enospc", "Недостаточно места на диске (ENOSPC). Освободите место и продолжите."
    err_no = getattr(exc, "errno", None)
    win_err = getattr(exc, "winerror", None)
    path_str = str(path)
    if err_no == errno.ENAMETOOLONG or win_err == 206 or (os.name == "nt" and len(path_str) >= 245):
        return "path_too_long", f"Слишком длинный путь Windows ({len(path_str)} симв.): {path_str}"
    if isinstance(exc, PermissionError) or err_no in {errno.EACCES, errno.EPERM, errno.EROFS} or win_err in {5, 19}:
        return "permission_denied", f"Нет прав на запись или папка доступна только для чтения: {path_str}"
    return "os_error", f"Ошибка файловой системы ({exc.__class__.__name__}): {exc}"


def estimate_recent_average_bytes(
    folder: Path,
    sample_limit: int = 200,
    default_bytes: int = DEFAULT_ESTIMATED_FILE_BYTES,
) -> int:
    """Estimate typical file size from recent downloaded images in *folder*."""
    if not folder.is_dir():
        return default_bytes
    sizes: list[int] = []
    for item in folder.rglob("*"):
        if item.is_file() and item.suffix.lower() in IMAGE_SUFFIXES:
            try:
                size = item.stat().st_size
            except OSError:
                continue
            if size > 0:
                sizes.append(size)
                if len(sizes) >= sample_limit:
                    break
    if not sizes:
        return default_bytes
    return max(1024, int(statistics.median(sizes)))


def forecast_volume_requirements(
    target_dir: Path,
    remaining_primary: int,
    *,
    carousel_multiplier: float = 1.25,
    create_zip: bool = False,
    concurrent_workers: int = 1,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
) -> dict[str, int | bool]:
    """Produce an approximate disk forecast (not a guarantee) for a target volume."""
    avg_bytes = estimate_recent_average_bytes(target_dir)
    remaining = max(0, int(remaining_primary))
    est_download = int(remaining * avg_bytes * max(1.0, carousel_multiplier))
    est_temp = max(0, int(concurrent_workers)) * avg_bytes
    est_zip = est_download if create_zip else 0
    est_total = est_download + est_temp + est_zip + max(0, int(safety_reserve_bytes))
    available = free_bytes(target_dir)
    return {
        "free_bytes": available,
        "avg_file_bytes": avg_bytes,
        "estimated_download_bytes": est_download,
        "estimated_temp_bytes": est_temp,
        "estimated_zip_bytes": est_zip,
        "estimated_total_bytes": est_total,
        "sufficient": available >= est_total,
    }


class DiskSpaceGuard:
    """Thread-safe reservation & capacity guard shared across concurrent workers."""

    def __init__(
        self,
        safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
        max_file_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    ) -> None:
        self.safety_reserve_bytes = max(0, int(safety_reserve_bytes))
        self.max_file_bytes = max(1024, int(max_file_bytes))
        self._lock = threading.Lock()
        self._reserved_bytes = 0

    @property
    def reserved_bytes(self) -> int:
        with self._lock:
            return self._reserved_bytes

    def check_capacity(self, target_dir: Path, needed_bytes: int, include_reservations: bool = True) -> tuple[bool, int, int]:
        """Return (ok, free_bytes, required_bytes) before starting or writing."""
        needed = max(0, int(needed_bytes))
        with self._lock:
            reserved = self._reserved_bytes if include_reservations else 0
        required = needed + reserved + self.safety_reserve_bytes
        available = free_bytes(target_dir)
        return available >= required, available, required

    def reserve(self, target_dir: Path, needed_bytes: int) -> tuple[bool, int, int]:
        """Atomically check capacity and reserve *needed_bytes* for an in-flight worker."""
        needed = max(0, int(needed_bytes))
        with self._lock:
            required = needed + self._reserved_bytes + self.safety_reserve_bytes
            available = free_bytes(target_dir)
            if available < required:
                return False, available, required
            self._reserved_bytes += needed
            return True, available, required

    def release(self, reserved_bytes: int) -> None:
        """Release previously reserved bytes."""
        amount = max(0, int(reserved_bytes))
        if amount == 0:
            return
        with self._lock:
            self._reserved_bytes = max(0, self._reserved_bytes - amount)


def format_bytes_human(num_bytes: int) -> str:
    """Format byte count into compact human-readable string."""
    value = float(max(0, int(num_bytes)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            if unit in ("B", "KB"):
                return f"{int(value)} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{int(num_bytes)} B"
