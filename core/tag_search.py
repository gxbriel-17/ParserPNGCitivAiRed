"""Global Civitai Images API tag search normalization, resolution, and scope helpers (Issue #25)."""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

TAG_CACHE_TTL_SECONDS = 3600.0
_TAG_NAME_CACHE: dict[str, tuple[float, list[tuple[str, str]]]] = {}


def normalize_tag_token(raw: str) -> str:
    """Normalize a user-entered tag token (strip leading #, whitespace, and collapse spaces)."""
    text = re.sub(r"\s+", " ", raw.strip().lstrip("#"))
    return text.casefold()


def parse_tag_tokens(raw_input: str) -> list[str]:
    """Parse space/comma/semicolon-separated #tags or numeric IDs preserving order and uniqueness."""
    tokens: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[,;\n]+|\s+(?=#)", raw_input.strip()):
        for sub in part.split():
            cleaned = normalize_tag_token(sub)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                tokens.append(cleaned)
    return tokens


def parse_numeric_tag_ids(tokens: Iterable[str]) -> tuple[list[str], list[str]]:
    """Split tokens into confirmed numeric Civitai tag IDs and unresolved text names.

    Never guesses numeric IDs for text names.
    """
    numeric_ids: list[str] = []
    unresolved: list[str] = []
    seen_ids: set[str] = set()
    for token in tokens:
        cleaned = normalize_tag_token(token)
        if not cleaned:
            continue
        if cleaned.isdigit():
            if cleaned not in seen_ids:
                seen_ids.add(cleaned)
                numeric_ids.append(cleaned)
        elif ":" in cleaned and cleaned.split(":", 1)[1].isdigit():
            tid = cleaned.split(":", 1)[1]
            if tid not in seen_ids:
                seen_ids.add(tid)
                numeric_ids.append(tid)
        else:
            unresolved.append(cleaned)
    return numeric_ids, unresolved


def cache_tag_lookup(query: str, matches: list[tuple[str, str]], now: float | None = None) -> None:
    """Store name -> [(id, name), ...] matches with TTL."""
    ts = time.monotonic() if now is None else now
    _TAG_NAME_CACHE[normalize_tag_token(query)] = (ts, list(matches))


def get_cached_tag_lookup(query: str, now: float | None = None) -> list[tuple[str, str]] | None:
    """Return cached tag matches if still within TTL."""
    entry = _TAG_NAME_CACHE.get(normalize_tag_token(query))
    if not entry:
        return None
    ts, matches = entry
    current = time.monotonic() if now is None else now
    if current - ts > TAG_CACHE_TTL_SECONDS:
        _TAG_NAME_CACHE.pop(normalize_tag_token(query), None)
        return None
    return list(matches)


@dataclass(frozen=True)
class TagSearchScope:
    """Normalized immutable scope for global Civitai image tag search."""

    tag_ids: tuple[str, ...]
    match_mode: str = "AND"  # "AND" or "OR"
    labels: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        normalized_ids = tuple(sorted({str(t).strip() for t in self.tag_ids if str(t).strip().isdigit()}, key=int))
        if not normalized_ids:
            raise ValueError("Укажите хотя бы один числовой ID тега для глобального поиска изображений.")
        mode = self.match_mode.upper().strip()
        if mode not in {"AND", "OR"}:
            raise ValueError(f"Unsupported tag match mode: {self.match_mode!r}")
        object.__setattr__(self, "tag_ids", normalized_ids)
        object.__setattr__(self, "match_mode", mode)

    @property
    def scope_id(self) -> str:
        payload = f"{self.match_mode}:{','.join(self.tag_ids)}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]

    @property
    def folder_name(self) -> str:
        display_parts = [re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", lbl).strip(" .") for lbl in self.labels if lbl.strip()]
        if not display_parts:
            display_parts = [f"tag_{tid}" for tid in self.tag_ids]
        joiner = " + " if self.match_mode == "AND" else " OR "
        stem = joiner.join(display_parts)[:90].strip(" .") or "tags"
        return f"{stem} [{self.scope_id}]"

    def output_dir(self, base_output: Path) -> Path:
        return Path(base_output) / "Tag_Search" / self.folder_name


def write_tag_search_info(
    target_dir: Path,
    scope: TagSearchScope,
    *,
    sort: str,
    period: str,
) -> Path:
    """Write human-readable search_info.txt inside Tag_Search/<scope>/."""
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    info_path = target / "search_info.txt"
    lines = [
        f"Source: Civitai Global Images API",
        f"Tag IDs: {', '.join(scope.tag_ids)}",
        f"Match Mode: {scope.match_mode}",
        f"Scope ID: {scope.scope_id}",
        f"Sort: {sort}",
        f"Period: {period}",
    ]
    if scope.labels:
        lines.append(f"Labels: {', '.join(scope.labels)}")
    info_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return info_path
