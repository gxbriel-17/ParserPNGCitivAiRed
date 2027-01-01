from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse


_USER_PATH_RE = re.compile(r"^/user/([^/?#]+)", re.IGNORECASE)
_ALLOWED_PROFILE_HOSTS = {"civitai.com", "www.civitai.com", "civitai.red", "www.civitai.red"}


def normalize_author_entry(raw: str) -> str | None:
    """Normalize a username, Civitai user profile URL, or numeric user ID."""
    text = str(raw or "").strip()
    if not text:
        return None
    if "://" in text or text.lower().startswith(("civitai.com/", "civitai.red/")):
        candidate = text if "://" in text else f"https://{text}"
        try:
            parsed = urlparse(candidate)
            host = (parsed.hostname or "").lower()
            if host in _ALLOWED_PROFILE_HOSTS:
                match = _USER_PATH_RE.match(parsed.path or "")
                if match:
                    username = match.group(1).strip()
                    return username.casefold() if username else None
        except ValueError:
            return None
        return None
    text = text.lstrip("@").strip()
    if not text or any(ch.isspace() for ch in text):
        return None
    return text.casefold()


def parse_author_entries(raw_text: str) -> list[str]:
    """Parse bulk author entries separated by whitespace, commas, or newlines."""
    tokens = re.split(r"[\s,;]+", str(raw_text or "").strip())
    seen: set[str] = set()
    result: list[str] = []
    for token in tokens:
        norm = normalize_author_entry(token)
        if norm and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def extract_item_author(item: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """Extract normalized (username, user_id) from a Civitai API image item."""
    raw_username = item.get("username")
    if not raw_username and isinstance(item.get("user"), Mapping):
        raw_username = item["user"].get("username")
    username = str(raw_username).strip().casefold() if raw_username is not None and str(raw_username).strip() else None

    raw_user_id = item.get("userId")
    if raw_user_id is None and isinstance(item.get("user"), Mapping):
        raw_user_id = item["user"].get("id")
    user_id = None
    if raw_user_id is not None and not isinstance(raw_user_id, bool):
        uid_str = str(raw_user_id).strip()
        if uid_str.isdigit():
            user_id = uid_str
    return username, user_id


@dataclass
class AuthorBlocklist:
    """Persistent author blocklist supporting usernames, profile URLs, and user IDs."""

    authors: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        seen: set[str] = set()
        cleaned: list[str] = []
        for entry in self.authors:
            norm = normalize_author_entry(str(entry))
            if norm and norm not in seen:
                seen.add(norm)
                cleaned.append(norm)
        self.authors = cleaned

    @classmethod
    def load(cls, path: Path) -> AuthorBlocklist:
        if not path.exists():
            return cls([])
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return cls([str(x) for x in data])
        if isinstance(data, dict):
            return cls([str(x) for x in data.get("authors", [])])
        return cls([])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        payload = {"authors": list(self.authors)}
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def sync_flat_list(self, flat_path: Path) -> None:
        flat_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = flat_path.with_suffix(flat_path.suffix + ".tmp")
        tmp.write_text(json.dumps(list(self.authors), indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, flat_path)

    def add_bulk(self, raw_text: str) -> int:
        existing = set(self.authors)
        added = 0
        for entry in parse_author_entries(raw_text):
            if entry not in existing:
                existing.add(entry)
                self.authors.append(entry)
                added += 1
        return added

    def remove(self, entry: str) -> bool:
        norm = normalize_author_entry(entry)
        if not norm:
            return False
        before = len(self.authors)
        self.authors = [a for a in self.authors if a != norm]
        return len(self.authors) < before

    def search(self, query: str) -> list[str]:
        q = str(query or "").strip().casefold()
        if not q:
            return list(self.authors)
        return [a for a in self.authors if q in a]

    def check_item(self, item: Mapping[str, Any]) -> str:
        """Return 'no_match', 'match', or 'missing_author' when blocklist is active."""
        if not self.authors:
            return "no_match"
        username, user_id = extract_item_author(item)
        if username is None and user_id is None:
            return "missing_author"
        blocked = set(self.authors)
        if (username and username in blocked) or (user_id and user_id in blocked):
            return "match"
        # A username cannot establish that a numeric ID is unblocked, and
        # an ID alone cannot establish that a blocked username is absent.
        if (not user_id and any(entry.isdigit() for entry in blocked)) or (
            not username and any(not entry.isdigit() for entry in blocked)
        ):
            return "missing_author"
        return "no_match"
