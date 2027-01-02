"""Streaming SHA-256 content deduplication, provenance linking, and visual duplicate reporting."""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from core.validator import validate_image_file

CHUNK_SIZE_BYTES = 1024 * 1024  # 1 MiB


def compute_file_sha256(path: Path, chunk_size: int = CHUNK_SIZE_BYTES) -> str:
    """Compute SHA-256 hex digest of *path* via bounded streaming reads."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def migrate_tracked_images_dedup_schema(cursor: sqlite3.Cursor) -> None:
    """Idempotently add sha256, post_id, canonical_path, and role columns to tracked_images."""
    cursor.execute("PRAGMA table_info(tracked_images)")
    columns = {row[1] for row in cursor.fetchall()}
    additions = (
        ("sha256", "TEXT"),
        ("post_id", "TEXT"),
        ("canonical_path", "TEXT"),
        ("role", "TEXT"),
    )
    for col_name, col_type in additions:
        if col_name not in columns:
            cursor.execute(f"ALTER TABLE tracked_images ADD COLUMN {col_name} {col_type}")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_tracked_images_sha256 ON tracked_images (sha256)")


def find_existing_by_sha256(
    connection: sqlite3.Connection,
    sha256: str,
    quality: str,
    *,
    scope_dir: Path | None = None,
) -> tuple[str, str] | None:
    """Find an existing valid tracked image (image_id, path) matching *sha256* and *quality*."""
    if not sha256:
        return None
    cols = {row[1] for row in connection.execute("PRAGMA table_info(tracked_images)")}
    if "sha256" not in cols:
        return None
    rows = connection.execute(
        "SELECT image_id, path FROM tracked_images WHERE sha256 = ? AND quality = ?",
        (sha256, quality),
    ).fetchall()
    resolved_scope = scope_dir.resolve() if scope_dir is not None else None
    for image_id, raw_path in rows:
        if not raw_path:
            continue
        candidate = Path(raw_path)
        if not candidate.is_file():
            continue
        if resolved_scope is not None:
            try:
                candidate.resolve().relative_to(resolved_scope)
            except ValueError:
                continue
        ok, _ = validate_image_file(candidate)
        if ok:
            return str(image_id), str(candidate)
    return None


def index_legacy_collection_hashes(connection: sqlite3.Connection, batch_limit: int = 200) -> int:
    """Incrementally populate sha256 for legacy tracked_images rows without altering files."""
    cols = {row[1] for row in connection.execute("PRAGMA table_info(tracked_images)")}
    if "sha256" not in cols:
        return 0
    rows = connection.execute(
        "SELECT image_key, path FROM tracked_images WHERE sha256 IS NULL AND path IS NOT NULL LIMIT ?",
        (max(1, int(batch_limit)),),
    ).fetchall()
    updated = 0
    for image_key, raw_path in rows:
        path = Path(raw_path)
        if not path.is_file():
            continue
        try:
            sha = compute_file_sha256(path)
        except OSError:
            continue
        connection.execute("UPDATE tracked_images SET sha256 = ? WHERE image_key = ?", (sha, image_key))
        updated += 1
    if updated:
        connection.commit()
    return updated


def compute_dhash(path: Path, hash_size: int = 8) -> int | None:
    """Compute a 64-bit perceptual difference hash (dHash) using Pillow, or None if unavailable."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(path) as img:
            gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
            pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
        value = 0
        width = hash_size + 1
        for row in range(hash_size):
            row_start = row * width
            for col in range(hash_size):
                value = (value << 1) | (1 if pixels[row_start + col] > pixels[row_start + col + 1] else 0)
        return value
    except (OSError, ValueError):
        return None


def find_visual_duplicate_candidates(
    paths: list[Path],
    *,
    max_hamming_distance: int = 4,
) -> list[tuple[Path, Path, int]]:
    """Report potentially visually similar image pairs without deleting or modifying any file."""
    hashed: list[tuple[Path, int]] = []
    for p in paths:
        h = compute_dhash(p)
        if h is not None:
            hashed.append((p, h))
    candidates: list[tuple[Path, Path, int]] = []
    for i in range(len(hashed)):
        p1, h1 = hashed[i]
        for j in range(i + 1, len(hashed)):
            p2, h2 = hashed[j]
            dist = (h1 ^ h2).bit_count()
            if dist <= max_hamming_distance:
                candidates.append((p1, p2, dist))
    return candidates
