from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from typing import Tuple


SCHEMA_VERSION = "2.0"


@dataclass(frozen=True)
class FilterPolicy:
    """Immutable content and quality filter policy for a download job."""

    browsing_levels: Tuple[int, ...] = (1,)
    orientation: str = "any"
    min_width: int = 0
    min_height: int = 0
    min_reactions: int = 0
    require_meta: bool = False
    include_words: Tuple[str, ...] = ()
    exclude_words: Tuple[str, ...] = ()
    gender: str = "any"
    skip_buzz: bool = True
    allow_unknown_rating: bool = False

    def __post_init__(self) -> None:
        if self.min_width < 0 or self.min_height < 0 or self.min_reactions < 0:
            raise ValueError("min_width, min_height, and min_reactions must be >= 0")
        if not self.browsing_levels:
            raise ValueError("browsing_levels must not be empty")

    def to_canonical_dict(self) -> dict:
        data = asdict(self)
        data["browsing_levels"] = sorted(set(self.browsing_levels))
        data["include_words"] = sorted(w.strip().lower() for w in self.include_words if w.strip())
        data["exclude_words"] = sorted(w.strip().lower() for w in self.exclude_words if w.strip())
        return data


@dataclass(frozen=True)
class JobSpec:
    """Immutable snapshot of a download job and its canonical request hash."""

    source: str
    output_dir: str
    model_id: str | None = None
    version_id: str | None = None
    username: str | None = None
    tag_ids: Tuple[str, ...] = ()
    base_models: Tuple[str, ...] = ()
    sort: str = "Most Collected"
    period: str = "AllTime"
    quality: str = "original"
    image_limit: int = 5000
    filter_policy: FilterPolicy = field(default_factory=FilterPolicy)
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("source must not be empty")
        if not self.output_dir.strip():
            raise ValueError("output_dir must not be empty")
        if self.image_limit < 0:
            raise ValueError("image_limit must be >= 0")

    def to_canonical_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "source": self.source.strip().lower(),
            "output_dir": os.path.normcase(os.path.abspath(os.path.expanduser(self.output_dir))),
            "model_id": self.model_id,
            "version_id": self.version_id,
            "username": self.username,
            "tag_ids": sorted(self.tag_ids),
            "base_models": sorted(self.base_models),
            "sort": self.sort,
            "period": self.period,
            "quality": self.quality,
            "image_limit": self.image_limit,
            "filter_policy": self.filter_policy.to_canonical_dict(),
        }

    def canonical_hash(self) -> str:
        payload = json.dumps(self.to_canonical_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
