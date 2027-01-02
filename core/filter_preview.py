"""Dry-run filter preview over Civitai API candidates without downloading CDN files (Issue #19)."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Iterable

from core.author_blocklist import AuthorBlocklist
from core.contracts import FilterPolicy

FEMALE_TOKENS = ("1girl", "2girls", "3girls", "multiple girls", "solo female", "girl", "woman", "female")
MALE_TOKENS = ("1boy", "2boys", "3boys", "multiple boys", "solo male", "boy", "man", "male")

HEURISTIC_DISCLAIMER = (
    "Фильтр пола и промпта является эвристикой по текстовым метаданным и не гарантирует визуальное содержание. "
    "Выборка не является точным прогнозом всей галереи."
)


@dataclass
class FilterPreviewReport:
    total_candidates: int = 0
    passed: int = 0
    rejected: int = 0
    unknown_metadata_count: int = 0
    reasons: dict[str, int] = field(default_factory=dict)
    overlapping_rejections: int = 0
    disclaimer: str = HEURISTIC_DISCLAIMER

    @property
    def most_restrictive_filter(self) -> str | None:
        if not self.reasons:
            return None
        return max(self.reasons.items(), key=lambda pair: (pair[1], pair[0]))[0]


def _extract_prompt(item: dict[str, Any]) -> str:
    meta = item.get("meta")
    if isinstance(meta, dict):
        inner = meta.get("meta") if isinstance(meta.get("meta"), dict) else meta
        for key in ("prompt", "Prompt"):
            val = inner.get(key)
            if isinstance(val, str):
                return val
    return ""


def _extract_browsing_level(item: dict[str, Any]) -> int | None:
    lvl = item.get("browsingLevel")
    if isinstance(lvl, int) and not isinstance(lvl, bool):
        return lvl
    nsfw = item.get("nsfwLevel")
    if isinstance(nsfw, int) and not isinstance(nsfw, bool):
        return nsfw
    return None


def _item_reasons(
    item: dict[str, Any],
    *,
    policy: FilterPolicy,
    blacklist_terms: list[str],
    author_blocklist: AuthorBlocklist | None,
    existing_ids: set[str],
) -> tuple[list[str], bool]:
    """Evaluate all filter rules for one candidate item; return (rejection_reasons, has_unknown_meta)."""
    reasons: list[str] = []
    iid = str(item.get("id") or "")
    if iid and iid in existing_ids:
        reasons.append("already_downloaded")

    level = _extract_browsing_level(item)
    if level is None:
        if not policy.allow_unknown_rating:
            reasons.append("unknown_rating")
    elif level not in policy.browsing_levels:
        reasons.append("rating")

    if author_blocklist is not None and bool(author_blocklist.authors):
        author_status = author_blocklist.check_item(item)
        if author_status in {"match", "blocked"}:
            reasons.append("author_blacklist")
        elif author_status == "unknown":
            reasons.append("unknown_author")

    w = item.get("width")
    h = item.get("height")
    if policy.orientation != "any":
        if not isinstance(w, int) or not isinstance(h, int) or w <= 0 or h <= 0:
            reasons.append("missing_dimensions")
        else:
            if policy.orientation == "portrait" and not (h > w):
                reasons.append("orientation")
            elif policy.orientation == "landscape" and not (w > h):
                reasons.append("orientation")
            elif policy.orientation == "square" and not (w == h):
                reasons.append("orientation")

    if policy.min_width > 0 and (not isinstance(w, int) or w < policy.min_width):
        reasons.append("min_width")
    if policy.min_height > 0 and (not isinstance(h, int) or h < policy.min_height):
        reasons.append("min_height")

    if policy.min_reactions > 0:
        stats = item.get("stats") or {}
        reactions = sum(
            int(stats.get(k, 0) or 0)
            for k in ("likeCount", "heartCount", "laughCount", "cryCount", "dislikeCount")
        )
        if reactions < policy.min_reactions:
            reasons.append("min_reactions")

    prompt = _extract_prompt(item)
    has_unknown_meta = not bool(prompt.strip())
    if policy.require_meta and has_unknown_meta:
        reasons.append("missing_metadata")

    prompt_lower = prompt.casefold()
    if policy.include_words and any(word.casefold() not in prompt_lower for word in policy.include_words):
        reasons.append("include_words")
    if policy.exclude_words and any(word.casefold() in prompt_lower for word in policy.exclude_words):
        reasons.append("exclude_words")
    if policy.skip_prompt_blacklist and blacklist_terms:
        if any(re.search(rf"(?<!\w){re.escape(term.casefold())}(?!\w)", prompt_lower) for term in blacklist_terms if term):
            reasons.append("prompt_blacklist")

    if policy.gender != "any" and prompt_lower:
        has_female = any(tok in prompt_lower for tok in FEMALE_TOKENS)
        has_male = any(tok in prompt_lower for tok in MALE_TOKENS)
        if policy.gender == "female_only" and (has_male or not has_female):
            reasons.append("gender_filter")
        elif policy.gender == "male_only" and (has_female or not has_male):
            reasons.append("gender_filter")

    return reasons, has_unknown_meta


def evaluate_filter_preview(
    items: Iterable[dict[str, Any]],
    *,
    policy: FilterPolicy,
    prompt_blacklist_terms: Iterable[str] = (),
    author_blocklist: AuthorBlocklist | None = None,
    existing_ids: set[str] | None = None,
    max_candidates: int = 100,
) -> FilterPreviewReport:
    """Evaluate up to *max_candidates* items without downloading files or mutating state.

    Overlapping rule: each rejected item records its primary (first-matched) reason in `reasons`
    so `passed + rejected == total_candidates` and `sum(reasons.values()) == rejected`, while
    `overlapping_rejections` counts items that matched multiple filter rules simultaneously.
    """
    report = FilterPreviewReport()
    terms = [t.strip() for t in prompt_blacklist_terms if t and t.strip()]
    known_ids = existing_ids or set()
    limit = max(1, int(max_candidates))

    for item in items:
        if report.total_candidates >= limit:
            break
        if not isinstance(item, dict) or item.get("type") == "video":
            continue
        report.total_candidates += 1
        item_reasons, unknown_meta = _item_reasons(
            item,
            policy=policy,
            blacklist_terms=terms,
            author_blocklist=author_blocklist,
            existing_ids=known_ids,
        )
        if unknown_meta:
            report.unknown_metadata_count += 1
        if not item_reasons:
            report.passed += 1
        else:
            report.rejected += 1
            if len(item_reasons) > 1:
                report.overlapping_rejections += 1
            primary = item_reasons[0]
            report.reasons[primary] = report.reasons.get(primary, 0) + 1
    return report
