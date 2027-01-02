"""Non-UI-thread collection inventory, search, and sorting helpers (Issue #23)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}


@dataclass(frozen=True)
class CollectionSummary:
    name: str
    target_id: str
    kind: str  # model, model_version, tag_search
    path: Path
    image_count: int
    total_bytes: int
    last_modified_ts: float
    status: str  # ready, partial_staging, empty

    @property
    def last_modified_str(self) -> str:
        if self.last_modified_ts <= 0:
            return "—"
        return datetime.fromtimestamp(self.last_modified_ts).strftime("%Y-%m-%d %H:%M")


def _read_info_kv(folder: Path) -> dict[str, str]:
    for fname in ("model_info.txt", "search_info.txt"):
        p = folder / fname
        if p.is_file():
            out: dict[str, str] = {}
            try:
                for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        out[k.strip().casefold()] = v.strip()
            except OSError:
                pass
            return out
    return {}


def scan_collections(root: Path) -> list[CollectionSummary]:
    """Scan *root* off the UI thread and return summary entries without modifying files."""
    root = Path(root)
    if not root.is_dir():
        return []
    entries: list[CollectionSummary] = []
    roots = (
        ("Model_ID_Search", "model"),
        ("Model_Version_ID_Search", "model_version"),
        ("Tag_Search", "tag_search"),
    )
    for sub, kind in roots:
        parent = root / sub
        if not parent.is_dir():
            continue
        for folder in sorted(parent.iterdir()):
            if not folder.is_dir():
                continue
            info = _read_info_kv(folder)
            name = info.get("title") or info.get("labels") or folder.name
            target_id = info.get("model id") or info.get("version id") or info.get("scope id") or ""
            if not target_id:
                m = re.search(r"\[([^\]]+)\]$", folder.name) or re.search(r"(\d+)$", folder.name)
                target_id = m.group(1) if m else ""

            img_count = 0
            total_bytes = 0
            latest_ts = 0.0
            has_staging = False
            for p in folder.rglob("*"):
                if not p.is_file():
                    continue
                if p.name.endswith(".part") or ".incoming" in p.parts:
                    has_staging = True
                if p.suffix.lower() in IMAGE_SUFFIXES and ".quarantine" not in p.parts:
                    img_count += 1
                    try:
                        st = p.stat()
                        total_bytes += st.st_size
                        if st.st_mtime > latest_ts:
                            latest_ts = st.st_mtime
                    except OSError:
                        pass
            status = "partial_staging" if has_staging else ("ready" if img_count > 0 else "empty")
            entries.append(
                CollectionSummary(
                    name=name,
                    target_id=target_id,
                    kind=kind,
                    path=folder,
                    image_count=img_count,
                    total_bytes=total_bytes,
                    last_modified_ts=latest_ts,
                    status=status,
                )
            )
    return entries


def filter_and_sort_collections(
    entries: list[CollectionSummary],
    *,
    query: str = "",
    sort_by: str = "date",  # name | files | size | date
    descending: bool = True,
) -> list[CollectionSummary]:
    q = query.strip().casefold()
    filtered = [
        e for e in entries
        if not q or q in e.name.casefold() or q in e.target_id.casefold() or q in e.kind.casefold()
    ]
    key_fn = {
        "name": lambda e: (e.name.casefold(), e.target_id),
        "files": lambda e: (e.image_count, e.name.casefold()),
        "size": lambda e: (e.total_bytes, e.name.casefold()),
        "date": lambda e: (e.last_modified_ts, e.name.casefold()),
    }.get(sort_by, lambda e: (e.last_modified_ts, e.name.casefold()))
    return sorted(filtered, key=key_fn, reverse=descending)
