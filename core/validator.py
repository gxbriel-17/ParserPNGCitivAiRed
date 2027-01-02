from __future__ import annotations

import hashlib
import os
from pathlib import Path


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


def validate_image_file(path: Path, *, deep_decode: bool = True) -> tuple[bool, str]:
    """Validate that a downloaded file is non-empty, has valid magic bytes, and decodes cleanly."""
    if not path.is_file():
        return False, "file_missing"
    size = path.stat().st_size
    if size <= 0:
        return False, "empty_file"
    with path.open("rb") as f:
        header = f.read(16)
    fmt = detect_image_format(header)
    if fmt is None:
        return False, "invalid_magic_bytes"
    if not deep_decode:
        return True, fmt
    try:
        from PIL import Image
        import warnings
    except ImportError:
        return True, fmt
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as image:
                decoded_fmt = (image.format or "").lower()
                if decoded_fmt not in {"png", "jpeg", "webp", "avif", "gif"}:
                    return False, "unsupported_format"
                image.verify()
            with Image.open(path) as image:
                image.load()
        return True, decoded_fmt
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return False, "decompression_bomb"
    except (OSError, ValueError, SyntaxError):
        return False, "corrupt_image"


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
