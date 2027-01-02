"""Image tag names observed in public Civitai image metadata."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from core.http_security import CivitaiApiRedirectHandler

SEED = Path(__file__).with_name("civitai_image_tags.json")
API = "https://civitai.com/api/v1/images"
_retry_until = 0.0


def image_tags(items):
    result = {}
    for image in items:
        if not isinstance(image, dict):
            continue
        for tag in image.get("tags") or []:
            if not isinstance(tag, dict):
                continue
            ident, name = tag.get("id"), tag.get("name")
            if type(ident) is int and ident > 0 and isinstance(name, str) and name.strip():
                result[str(ident)] = name.strip()
    return result


def load_catalog(path):
    tags = {}
    for source in (SEED, Path(path)):
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
            for ident, name in data.get("tags", data).items():
                if str(ident).isascii() and str(ident).isdigit() and int(ident) > 0 and isinstance(name, str):
                    tags[str(int(ident))] = name
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return tags


def search_catalog(tags, query, limit=8):
    query = query.strip().casefold()
    if not query:
        return []
    matches = [(ident, name) for ident, name in tags.items() if query in name.casefold()]
    matches.sort(key=lambda pair: (pair[1].casefold() != query, pair[1].casefold(), int(pair[0])))
    return [{"id": ident, "name": name} for ident, name in matches[:limit]]


def save_catalog(path, tags, cursor, browsing_level=1):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"tags": tags, "cursor": cursor, "browsing_level": browsing_level}, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def load_cursor(path, browsing_level=1):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("browsing_level", 1) != browsing_level:
            return ""
        return str(data.get("cursor") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def fetch_tag_sample(cursor="", api_key="", pages=3, browsing_level=1):
    """Read at most three public pages. Stop on 429."""
    global _retry_until
    if time.monotonic() < _retry_until:
        return {}, cursor, "Лимит запросов Civitai. Повторите позже."
    opener = build_opener(CivitaiApiRedirectHandler())
    found = {}
    count = min(max(pages, 1), 3)
    for page in range(count):
        params = {"withTags": "true", "limit": 20, "sort": "Most Reactions",
                  "period": "AllTime"}
        if isinstance(browsing_level, int) and browsing_level > 0:
            params["browsingLevel"] = browsing_level
        if cursor:
            params["cursor"] = cursor
        headers = {"Accept": "application/json", "User-Agent": "ParserPNGCitivAiRed/1.0"}
        if api_key:
            headers["Authorization"] = "Bearer " + api_key
        request = Request(API + "?" + urlencode(params), headers=headers)
        try:
            with opener.open(request, timeout=15) as response:
                data = json.load(response)
        except HTTPError as exc:
            if exc.code == 429:
                try:
                    delay = max(1, int(exc.headers.get("Retry-After", "60")))
                except (ValueError, TypeError):
                    delay = 60
                _retry_until = time.monotonic() + delay
                return found, cursor, f"Лимит запросов Civitai (429). Повторите через {delay} с."
            return found, cursor, f"Civitai вернул HTTP {exc.code}."
        except (URLError, OSError, ValueError):
            return found, cursor, "Не удалось получить данные Civitai. Проверьте соединение."
        found.update(image_tags(data.get("items") or []))
        next_cursor = str((data.get("metadata") or {}).get("nextCursor") or "")
        if not next_cursor or next_cursor == cursor:
            return found, "", ""
        cursor = next_cursor
        if page < count - 1:
            time.sleep(1)
    return found, cursor, ""


def resolve_tag_text(tags, text):
    """Resolve exact, unambiguous image-tag names and explicit numeric IDs."""
    text = text.strip()
    if not text:
        return [], []
    parts = [part.strip() for part in text.split("#") if part.strip()] if "#" in text else [text]
    by_name = {}
    for ident, name in tags.items():
        by_name.setdefault(name.casefold(), []).append(ident)
    ids, unresolved = [], []
    for part in parts:
        if part.isascii() and part.isdigit() and int(part) > 0:
            candidates = [str(int(part))]
        else:
            candidates = by_name.get(part.casefold(), [])
        if len(candidates) != 1:
            unresolved.append(part)
        elif candidates[0] not in ids:
            ids.append(candidates[0])
    return ids, unresolved
