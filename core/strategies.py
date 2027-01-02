"""Download version-ordering strategies and metadata parsing (Issue #14)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class ModelVersionMeta:
    """Published version metadata used by version-ordering strategies."""

    version_id: int
    name: str
    published_at: str | None = None
    created_at: str | None = None
    status: str | None = None


def parse_iso_timestamp(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime, or None."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def coerce_version_meta(raw: dict[str, Any] | ModelVersionMeta) -> ModelVersionMeta | None:
    """Normalize a raw Civitai version dict or ModelVersionMeta into ModelVersionMeta."""
    if isinstance(raw, ModelVersionMeta):
        return raw
    if not isinstance(raw, dict):
        return None
    vid = raw.get("id")
    if not isinstance(vid, int):
        return None
    name = str(raw.get("name") or f"version_{vid}")
    published_at = raw.get("publishedAt")
    if not isinstance(published_at, str) or not published_at.strip():
        published_at = None
    created_at = raw.get("createdAt")
    if not isinstance(created_at, str) or not created_at.strip():
        created_at = None
    status = raw.get("status")
    status_str = str(status) if isinstance(status, str) and status.strip() else None
    return ModelVersionMeta(
        version_id=vid,
        name=name,
        published_at=published_at,
        created_at=created_at,
        status=status_str,
    )


def sort_versions_newest_first(
    versions: list[dict[str, Any] | ModelVersionMeta],
) -> list[ModelVersionMeta]:
    """Sort versions strictly by publishedAt DESC; unknown dates follow deterministically.

    Never substitutes updatedAt, version name, or version ID for publishedAt.
    """
    normalized: list[ModelVersionMeta] = []
    for item in versions:
        meta = coerce_version_meta(item)
        if meta is None:
            continue
        if meta.status and meta.status.casefold() in {"draft", "deleted"}:
            continue
        normalized.append(meta)

    def _sort_key(meta: ModelVersionMeta) -> tuple[int, float, int]:
        dt = parse_iso_timestamp(meta.published_at)
        if dt is not None:
            return (0, -dt.timestamp(), -meta.version_id)
        return (1, 0.0, -meta.version_id)

    return sorted(normalized, key=_sort_key)
