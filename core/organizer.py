from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path


_UNSAFE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_segment(value: str, fallback: str = "unknown") -> str:
    """Sanitize a path segment for Windows/POSIX filesystems."""
    cleaned = _UNSAFE_CHARS.sub("_", value.strip()).strip(". ")
    return cleaned or fallback


def post_group_dir(base_dir: Path, source: str, post_id: str | int) -> Path:
    """Return a collision-free directory for a post/carousel scoped by source."""
    src = sanitize_segment(source.lower(), "source")
    pid = sanitize_segment(str(post_id), "post")
    return base_dir / f"{src}_post_{pid}"


@dataclass
class ManifestItem:
    index: int
    image_id: str
    filename: str
    sha256: str
    format: str
    status: str = "complete"


@dataclass
class GroupManifest:
    """Deterministic manifest for a post/carousel group."""

    source: str
    post_id: str
    items: list[ManifestItem] = field(default_factory=list)

    def add_item(self, item: ManifestItem) -> None:
        self.items.append(item)

    def save(self, group_dir: Path) -> Path:
        group_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = group_dir / "manifest.json"
        tmp_path = group_dir / "manifest.json.tmp"
        payload = {
            "source": self.source,
            "post_id": self.post_id,
            "items": [asdict(i) for i in sorted(self.items, key=lambda x: x.index)],
        }
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp_path, manifest_path)
        return manifest_path
