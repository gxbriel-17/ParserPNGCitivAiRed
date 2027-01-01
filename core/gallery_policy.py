"""Shared gallery scope, post, and author filtering policy for Desktop."""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from core.author_blocklist import extract_item_author, normalize_author_entry


def normalize_author_list(entries: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in entries:
        norm = normalize_author_entry(str(raw))
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def author_filter_decision(
    item: Mapping[str, Any],
    blocked_authors: Sequence[str],
    *,
    enabled: bool = True,
    unknown_author_policy: str = "skip",
) -> str:
    """Return 'no_match', 'match', or 'missing_author' without false-blocking by numeric ID."""
    if not enabled:
        return "no_match"
    blocked = set(normalize_author_list(blocked_authors))
    if not blocked:
        return "no_match"
    username, user_id = extract_item_author(item)
    if username is None and user_id is None:
        return "missing_author" if unknown_author_policy == "skip" else "no_match"
    if (username and username in blocked) or (user_id and user_id in blocked):
        return "match"
    return "no_match"


def item_matches_gallery_scope(
    item: Mapping[str, Any],
    *,
    model_id: str | int | None = None,
    version_id: str | int | None = None,
    known_version_ids: Sequence[str | int] | None = None,
    expected_post_id: str | int | None = None,
) -> tuple[bool, str]:
    """Verify whether an API item belongs to the target model/version/post scope."""
    if expected_post_id is not None:
        item_post_id = item.get("postId")
        if item_post_id is None or str(item_post_id) != str(expected_post_id):
            return False, "Invalid carousel postId"

    raw_mvids = item.get("modelVersionIds")
    item_mvids: set[str] = set()
    if isinstance(raw_mvids, (list, tuple, set)):
        item_mvids = {str(v) for v in raw_mvids if v is not None and str(v).isdigit()}
    elif item.get("modelVersionId") is not None and str(item.get("modelVersionId")).isdigit():
        item_mvids = {str(item["modelVersionId"])}

    if version_id is not None:
        target_vid = str(version_id)
        if not item_mvids:
            return False, "Missing modelVersionIds"
        if target_vid not in item_mvids:
            return False, "Wrong modelVersionId"
        return True, "ok"

    if model_id is not None and known_version_ids is not None:
        allowed_vids = {str(v) for v in known_version_ids if str(v).isdigit()}
        if allowed_vids:
            if not item_mvids:
                return False, "Missing modelVersionIds"
            if not (item_mvids & allowed_vids):
                return False, "Wrong modelId"
    return True, "ok"
