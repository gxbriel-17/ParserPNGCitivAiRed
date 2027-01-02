"""Validated immutable contracts for download jobs."""
from __future__ import annotations

import hashlib
import json
import os
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Tuple

from .author_blocklist import normalize_author_entry
from .civitai_url import parse_civitai_model_url

SCHEMA_VERSION = "2.0"
ALLOWED_BROWSING_LEVELS = frozenset({1, 2, 4, 8, 16})
ALLOWED_ORIENTATIONS = frozenset({"any", "portrait", "landscape", "square"})
ALLOWED_GENDERS = frozenset({"any", "female_only", "male_only"})
ALLOWED_QUALITIES = frozenset({"original", "sd"})
ALLOWED_SORTS = frozenset({"Most Reactions", "Most Comments", "Most Collected", "Newest", "Oldest", "Random"})
ALLOWED_PERIODS = frozenset({"AllTime", "Year", "Month", "Week", "Day"})
ALLOWED_VERSION_DISTRIBUTIONS = frozenset({"combined", "balanced"})
ALLOWED_TARGET_TYPES = frozenset({"model", "model_version", "image_tags"})
ALLOWED_TAG_MATCH_MODES = frozenset({"AND", "OR"})


def _normalize_terms(values: Tuple[str, ...]) -> Tuple[str, ...]:
    normalized = {
        " ".join(unicodedata.normalize("NFKC", str(value)).casefold().split())
        for value in values
        if str(value).strip()
    }
    return tuple(sorted(normalized))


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
    skip_prompt_blacklist: bool = True
    blocked_authors: Tuple[str, ...] = ()
    allow_unknown_rating: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.browsing_levels, (str, bytes)):
            raise ValueError("browsing_levels must be a sequence of numeric level flags")
        if any(isinstance(level, bool) or not isinstance(level, int) for level in self.browsing_levels):
            raise ValueError("browsing_levels must contain integer flags")
        levels = tuple(sorted(set(self.browsing_levels)))
        if not levels or any(level not in ALLOWED_BROWSING_LEVELS for level in levels):
            raise ValueError("browsing_levels must contain one or more supported levels")
        object.__setattr__(self, "browsing_levels", levels)
        for name in ("min_width", "min_height", "min_reactions"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        orientation = self.orientation.strip().casefold()
        gender = self.gender.strip().casefold()
        if orientation not in ALLOWED_ORIENTATIONS:
            raise ValueError(f"unsupported orientation: {self.orientation!r}")
        if gender not in ALLOWED_GENDERS:
            raise ValueError(f"unsupported gender filter: {self.gender!r}")
        object.__setattr__(self, "orientation", orientation)
        object.__setattr__(self, "gender", gender)
        object.__setattr__(self, "include_words", _normalize_terms(self.include_words))
        object.__setattr__(self, "exclude_words", _normalize_terms(self.exclude_words))
        if isinstance(self.blocked_authors, (str, bytes)):
            raise ValueError("blocked_authors must be a sequence, not a string")
        normalized_authors = {
            norm for value in self.blocked_authors if (norm := normalize_author_entry(str(value)))
        }
        object.__setattr__(self, "blocked_authors", tuple(sorted(normalized_authors)))
        if not isinstance(self.require_meta, bool) or not isinstance(self.skip_prompt_blacklist, bool):
            raise ValueError("filter flags must be booleans")
        if self.allow_unknown_rating:
            raise ValueError("unknown ratings must fail closed")

    def to_canonical_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class JobSpec:
    """Immutable, credential-free snapshot of one download request."""

    source: str
    output_dir: str
    model_id: str = ""
    source_url: str = ""
    target_dir: str | None = None
    version_id: str | None = None
    target_type: str = "model"
    search_tags: Tuple[str, ...] = ()
    tag_match: str = "AND"
    complete_tag_carousels: bool = True
    username: str | None = None
    tag_ids: Tuple[str, ...] = ()
    base_models: Tuple[str, ...] = ()
    sort: str = "Most Collected"
    period: str = "AllTime"
    version_distribution: str = "combined"
    quality: str = "original"
    image_limit: int = 5000
    workers: int = 5
    redownload: bool = False
    restart_scan: bool = False
    verify_existing_posts: bool = False
    save_meta: bool = False
    create_zip: bool = False
    filter_policy: FilterPolicy = field(default_factory=FilterPolicy)
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        source = self.source.strip().casefold()
        if source != "civitai":
            raise ValueError(f"unsupported source: {self.source!r}")
        object.__setattr__(self, "source", source)
        target_type = str(self.target_type).strip()
        if target_type not in ALLOWED_TARGET_TYPES:
            raise ValueError(f"unsupported target_type: {self.target_type!r}")
        object.__setattr__(self, "target_type", target_type)
        tag_match = str(self.tag_match).strip().upper()
        if tag_match not in ALLOWED_TAG_MATCH_MODES:
            raise ValueError(f"unsupported tag_match: {self.tag_match!r}")
        object.__setattr__(self, "tag_match", tag_match)
        normalized_search_tags = tuple(str(t).strip() for t in self.search_tags if str(t).strip())
        object.__setattr__(self, "search_tags", normalized_search_tags)
        model_id = str(self.model_id).strip()
        version_id = str(self.version_id).strip() if self.version_id is not None else None
        if target_type == "image_tags":
            if model_id or version_id is not None:
                raise ValueError("image_tags target must not set model_id or version_id")
            if not normalized_search_tags or not all(t.isdigit() for t in normalized_search_tags):
                raise ValueError("search_tags must contain numeric tag IDs for image_tags target")
            object.__setattr__(self, "model_id", "")
            object.__setattr__(self, "version_id", None)
            object.__setattr__(self, "source_url", self.source_url.strip())
        else:
            if not model_id.isdigit():
                raise ValueError("model_id must be numeric")
            object.__setattr__(self, "model_id", model_id)
            if version_id is not None and not version_id.isdigit():
                raise ValueError("version_id must be numeric")
            object.__setattr__(self, "version_id", version_id)
            source_url = self.source_url.strip()
            if not source_url:
                source_url = f"https://civitai.com/models/{model_id}"
                if version_id:
                    source_url += f"?modelVersionId={version_id}"
            parsed_model_id, parsed_version_id, canonical_url = parse_civitai_model_url(source_url)
            if (parsed_model_id, parsed_version_id) != (model_id, version_id):
                raise ValueError("source_url model/version does not match the job IDs")
            object.__setattr__(self, "source_url", canonical_url)
        if isinstance(self.image_limit, bool) or not isinstance(self.image_limit, int) or self.image_limit < 0:
            raise ValueError("image_limit must be >= 0")
        if isinstance(self.workers, bool) or not isinstance(self.workers, int) or not 1 <= self.workers <= 16:
            raise ValueError("workers must be between 1 and 16")
        quality = self.quality.strip().casefold()
        if quality not in ALLOWED_QUALITIES:
            raise ValueError(f"unsupported quality: {self.quality!r}")
        object.__setattr__(self, "quality", quality)
        if self.sort not in ALLOWED_SORTS or self.period not in ALLOWED_PERIODS:
            raise ValueError("sort or period is not supported")
        if self.version_distribution not in ALLOWED_VERSION_DISTRIBUTIONS:
            raise ValueError(f"unsupported version_distribution: {self.version_distribution!r}")
        for name in ("redownload", "restart_scan", "verify_existing_posts", "save_meta", "create_zip"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be a boolean")
        if not str(self.output_dir).strip():
            raise ValueError("output_dir must not be empty")
        resolved_output = os.path.normcase(str(Path(self.output_dir).expanduser().resolve()))
        object.__setattr__(self, "output_dir", resolved_output)
        if self.target_dir is not None:
            target_dir = str(self.target_dir).strip()
            if not target_dir:
                raise ValueError("target_dir must be a non-empty path when provided")
            object.__setattr__(self, "target_dir", os.path.normcase(str(Path(target_dir).expanduser().resolve())))
        if isinstance(self.tag_ids, (str, bytes)) or isinstance(self.base_models, (str, bytes)):
            raise ValueError("tag_ids and base_models must be sequences, not strings")
        object.__setattr__(self, "tag_ids", tuple(sorted({str(x).strip() for x in self.tag_ids if str(x).strip()})))
        if any(not tag.isdigit() for tag in self.tag_ids):
            raise ValueError("tag_ids must contain numeric IDs")
        base_models = {unicodedata.normalize("NFKC", str(value)).strip() for value in self.base_models if str(value).strip()}
        object.__setattr__(self, "base_models", tuple(sorted(base_models, key=str.casefold)))
        if self.username is not None:
            username = unicodedata.normalize("NFKC", self.username).strip()
            object.__setattr__(self, "username", username or None)

    def to_canonical_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "source": self.source,
            "source_url": self.source_url,
            "output_dir": self.output_dir,
            "target_dir": self.target_dir,
            "model_id": self.model_id,
            "version_id": self.version_id,
            "username": self.username,
            "tag_ids": self.tag_ids,
            "base_models": tuple(sorted((value.casefold() for value in self.base_models))),
            "sort": self.sort,
            "period": self.period,
            "quality": self.quality,
            "image_limit": self.image_limit,
            "workers": self.workers,
            "redownload": self.redownload,
            "restart_scan": self.restart_scan,
            "verify_existing_posts": self.verify_existing_posts,
            "save_meta": self.save_meta,
            "create_zip": self.create_zip,
            "filter_policy": self.filter_policy.to_canonical_dict(),
        }

    def canonical_hash(self) -> str:
        payload = json.dumps(self.to_canonical_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
