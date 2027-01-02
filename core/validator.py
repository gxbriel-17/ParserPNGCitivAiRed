from __future__ import annotations

import hashlib
import os
from pathlib import Path
from core.disk_budget import MAX_IMAGE_BYTES

MAX_FRAME_PIXELS = 100_000_000
MAX_TOTAL_PIXELS = 400_000_000
MAX_FRAMES = 256


def detect_image_format(header: bytes) -> str | None:
    """Detect image format from file magic bytes."""
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    if len(header) >= 12 and header[4:8] == b"ftyp" and header[8:12] in (b"avif", b"avis"):
        return "avif"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    return None


def validate_image_file(path: Path) -> tuple[bool, str]:
    """Verify the container and decode pixels before accepting a download."""
    if not path.is_file():
        return False, "file_missing"
    if path.stat().st_size <= 0:
        return False, "empty_file"
    if path.stat().st_size > MAX_IMAGE_BYTES:
        return False, "file_too_large"
    try:
        from PIL import Image
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as image:
                fmt = (image.format or "").lower()
                if fmt not in {"png", "jpeg", "webp", "avif", "gif"}:
                    return False, "unsupported_format"
                image.verify()
            with Image.open(path) as image:
                frames = getattr(image, "n_frames", 1)
                if frames > MAX_FRAMES:
                    return False, "too_many_frames"
                total = 0
                for index in range(frames):
                    image.seek(index)
                    pixels = image.width * image.height
                    total += pixels
                    if pixels > MAX_FRAME_PIXELS or total > MAX_TOTAL_PIXELS:
                        return False, "too_many_pixels"
                    image.load()
        return True, fmt
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return False, "invalid_image"


def validate_video_file(path: Path) -> tuple[bool, str]:
    """Check basic MP4/WebM container signatures for the vendored engine's video mode."""
    if not path.is_file():
        return False, "file_missing"
    if path.stat().st_size <= 0:
        return False, "empty_file"
    with path.open("rb") as file:
        header = file.read(16)
    if len(header) >= 12 and header[4:8] == b"ftyp":
        return True, "mp4"
    if header.startswith(b"\x1a\x45\xdf\xa3"):
        return True, "webm"
    return False, "invalid_video_signature"


def atomic_write_bytes(target: Path, data: bytes) -> str:
    """Atomically write bytes to target via temp file + os.replace and return SHA-256."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    with tmp_path.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, target)
    return hashlib.sha256(data).hexdigest()
