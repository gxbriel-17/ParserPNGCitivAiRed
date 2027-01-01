"""Audit downloaded image IDs against public Civitai metadata. No images are fetched."""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

from core.author_blocklist import AuthorBlocklist

TARGETS = (
    "1boy", "2boys", "3boys", "4boys", "5boys", "multiple boys", "solo male",
    "male", "bara", "bishounen", "bishonen", "yaoi", "boys love", "male focus",
    "futanari", "futa", "dickgirl", "dick girl", "femboy", "shemale", "trap",
    "furry", "furries", "anthro", "fursona", "kemono", "feral",
    "gore", "guro", "dismemberment", "body horror", "coprophilia", "bestiality",
)


def target_prompt(prompt: str) -> bool:
    text = unicodedata.normalize("NFKC", prompt).casefold()
    text = re.split(r"(?im)\bnegative\s+prompt\s*:", text, maxsplit=1)[0]
    text = re.sub(r"(?<!\w)male[\W_]+gaze(?!\w)", " ", text)
    text = re.sub(r"[_-]+", " ", text)
    return any(re.search(r"(?<!\w)" + re.escape(term).replace(r"\ ", r"[\W_]+") + r"(?!\w)", text)
               for term in TARGETS)


def fetch(url: str) -> dict:
    for attempt in range(5):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 CivitaiLocalAudit/1.0"})
            with urllib.request.urlopen(request, timeout=35) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 4:
                raise
            value = exc.headers.get("Retry-After", "")
            time.sleep(max(float(value) if value.isdigit() else 0, 2 ** (attempt + 1)))
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError("Request retries exhausted")


def candidate_authors(found: dict[str, dict]) -> dict[str, dict[str, set[bool | None]]]:
    posts: dict[str, dict[str, set[bool | None]]] = defaultdict(lambda: defaultdict(set))
    for record in found.values():
        posts[record["user"]][record["post"]].add(record["target"])
    return posts


def eligible_authors(posts: dict[str, dict[str, set[bool | None]]]) -> set[str]:
    return {user for user, entries in posts.items()
            if len(entries) >= 5 and all(values == {True} for values in entries.values())}


def update_live(found: dict[str, dict], config_path: Path, flat_path: Path) -> None:
    """Update only audit-owned entries; never remove pre-existing blacklist entries."""
    state_path = config_path.with_name("author-audit-added.json")
    owned = set(json.loads(state_path.read_text(encoding="utf-8"))) if state_path.exists() else set()
    eligible = eligible_authors(candidate_authors(found))
    config = AuthorBlocklist.load(config_path)
    existing = set(config.authors)
    removed = (owned - eligible) & existing
    added = eligible - existing
    if added or removed:
        for author in removed:
            config.remove(author)
        config.add_bulk(" ".join(sorted(added)))
        config.save(config_path)
        config.sync_flat_list(flat_path)
        print(f"Live blacklist: added {len(added)}, removed {len(removed)}, total {len(config.authors)}", flush=True)
    owned = (owned | added) - removed
    temp = state_path.with_suffix(".tmp")
    temp.write_text(json.dumps(sorted(owned), ensure_ascii=False), encoding="utf-8")
    os.replace(temp, state_path)


def run(root: Path, cache_path: Path, config_path: Path, flat_path: Path, apply: bool, live: bool = False) -> None:
    models: dict[str, set[str]] = defaultdict(set)
    for folder in root.iterdir():
        match = re.search(r"\[(\d+)\]$", folder.name)
        if not folder.is_dir() or not match:
            continue
        for file in folder.rglob("*"):
            if file.is_file() and file.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".avif"} and file.stem.isdigit():
                models[match[1]].add(file.stem)
    if not models:
        raise ValueError("No model folders with numeric image filenames found")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    all_ids = set().union(*models.values())
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    found = {key: value for key, value in cache.get("records", {}).items() if key in all_ids}
    checked = set(cache.get("checked", []))
    # Reuse metadata already collected during a model-gallery scan.
    legacy = cache_path.with_name("author-audit-cache.json")
    if legacy.exists() and legacy != cache_path:
        old = json.loads(legacy.read_text(encoding="utf-8"))
        for model in old.values():
            for key, value in model.get("records", {}).items():
                if key in all_ids:
                    found.setdefault(key, value)
                    checked.add(key)
    pending = sorted(all_ids - checked - set(found), key=int)

    def checkpoint() -> None:
        temp = cache_path.with_suffix(".tmp")
        temp.write_text(json.dumps({"records": found, "checked": sorted(checked)}, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, cache_path)
        if live:
            update_live(found, config_path, flat_path)

    if live:
        checkpoint()
    for offset in range(0, len(pending), 100):
        batch = pending[offset:offset + 100]
        url = "https://civitai.com/api/v1/images?" + urllib.parse.urlencode({
            "ids": ",".join(batch), "limit": 100, "browsingLevel": 31, "withMeta": "true",
        })
        data = fetch(url)
        if (data.get("metadata") or {}).get("nextPage"):
            raise ValueError("Unexpected pagination for an explicit ID batch")
        for item in data.get("items", []):
            image_id = str(item.get("id", ""))
            if image_id not in batch:
                raise ValueError("API returned an ID outside the requested batch")
            meta = item.get("meta") or {}
            if isinstance(meta, dict) and isinstance(meta.get("meta"), dict):
                meta = meta["meta"]
            prompt = meta.get("prompt") if isinstance(meta, dict) else None
            username = item.get("username")
            if username:
                found[image_id] = {
                    "user": str(username).strip().casefold(),
                    "post": str(item.get("postId") or image_id),
                    "target": target_prompt(prompt) if isinstance(prompt, str) and prompt.strip() else None,
                }
        checked.update(batch)
        if (offset // 100 + 1) % 10 == 0 or offset + 100 >= len(pending):
            checkpoint()
            print(f"Checked {len(checked)}/{len(all_ids)} IDs; matched {len(found)}", flush=True)
        time.sleep(1.2)
    checkpoint()
    posts = candidate_authors(found)
    candidates = sorted(eligible_authors(posts))
    report = {
        "local_unique_ids": len(set().union(*models.values())), "matched_with_author": len(found),
        "minimum_distinct_posts": 5,
        "candidates": [{"username": user, "posts": len(posts[user])} for user in candidates],
    }
    report_path = cache_path.with_name("author-audit-report.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if apply:
        blocklist = AuthorBlocklist.load(config_path)
        added = blocklist.add_bulk(" ".join(candidates))
        blocklist.save(config_path)
        blocklist.sync_flat_list(flat_path)
        print(f"Added {added} authors; total {len(blocklist.authors)}", flush=True)
    print(f"Candidates {len(candidates)}; report {report_path}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    app = Path(os.environ["LOCALAPPDATA"]) / "ParserPNGCitivAiRed"
    run(args.root, app / "author-audit-cache-v2.json", app / "author_blocklist.json",
        Path(__file__).resolve().parents[1] / "CivitAI_Image_grabber_upstream" / "author_blocklist.json", args.apply, args.live)
