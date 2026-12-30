"""Gallery membership and author filtering shared with the browser policy."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

HOSTS = {"civitai.com", "www.civitai.com", "civitai.red", "www.civitai.red"}


def author_entry(raw):
    value = str(raw).strip()
    source = value
    if "://" in value:
        url = urlsplit(value)
        match = re.fullmatch(r"/user/([A-Za-z0-9_-]+)/?", url.path, re.I)
        if url.scheme != "https" or url.netloc.casefold() not in HOSTS or not match:
            raise ValueError(f"Некорректная ссылка автора: {value}")
        value = match.group(1)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError(f"Некорректный автор: {value}")
    kind = "id" if value.isdigit() else "username"
    return {"kind": kind, "value": value.lower(), "source": source}


def parse_authors(text):
    text = text.strip()
    if not text:
        return []
    if text.startswith(("{", "[")):
        data = json.loads(text)
        entries = data.get("entries", []) if isinstance(data, dict) else data
        if not isinstance(entries, list):
            raise ValueError("Некорректный список авторов")
        values = []
        for entry in entries:
            if isinstance(entry, dict):
                parsed = author_entry(entry.get("value", ""))
                if entry.get("kind") != parsed["kind"]:
                    raise ValueError("Некорректный тип автора")
                parsed["source"] = str(entry.get("source") or parsed["source"])
                values.append(parsed)
            else:
                values.append(author_entry(entry))
    else:
        values = [author_entry(v) for v in re.split(r"[,;\n\r]+", text) if v.strip()]
    return list({(v["kind"], v["value"]): v for v in values}.values())


def author_config(data=None):
    data = data or {}
    if not isinstance(data, dict) or data.get("version", 1) != 1:
        raise ValueError("Неподдерживаемая версия списка авторов")
    if not isinstance(data.get("enabled", True), bool) or not isinstance(data.get("allow_unknown", False), bool):
        raise ValueError("Некорректные настройки авторов")
    return {"version": 1, "enabled": data.get("enabled", True),
            "allow_unknown": data.get("allow_unknown", False),
            "entries": parse_authors(json.dumps({"entries": data.get("entries", [])}))}


def author_path():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config") / "ParserPNGCitivAiRed"
    return base / "author_blacklist.json"


def load_authors(path=None):
    path = Path(path or author_path())
    if not path.exists():
        return author_config()
    return author_config(json.loads(path.read_text(encoding="utf-8")))


def save_authors(path, data):
    path = Path(path)
    data = author_config(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def creator(item):
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    creator_data = item.get("creator") if isinstance(item.get("creator"), dict) else {}
    name = item.get("username") or user.get("username") or creator_data.get("username")
    uid = item.get("userId") or item.get("creatorId") or user.get("id") or creator_data.get("id")
    return (str(name).strip() if name else None, str(uid) if uid is not None and str(uid).isdigit() else None)


def author_rejection(item, config):
    if not config["enabled"]:
        return None
    name, uid = creator(item)
    names = {e["value"] for e in config["entries"] if e["kind"] == "username"}
    ids = {e["value"] for e in config["entries"] if e["kind"] == "id"}
    if (name and name.casefold() in names) or (uid and uid in ids):
        return "Author blocked"
    if not config["allow_unknown"] and (not name and not uid or names and not name or ids and not uid):
        return "Unknown author"
    return None


def gallery_rejection(item, version_ids, post_id=None):
    if not isinstance(item, dict) or not str(item.get("id", "")).isdigit() or not item.get("url") or item.get("type") != "image":
        return "Incomplete gallery metadata"
    if post_id is not None and str(item.get("postId") or "") != str(post_id):
        return "Invalid postId"
    if not str(item.get("postId") or "").isdigit():
        return "Incomplete gallery metadata"
    if str(item.get("browsingLevel", item.get("nsfwLevel"))) not in {"1", "2", "4", "8", "16"}:
        return "Unknown rating"
    versions = item.get("modelVersionIds")
    if not isinstance(versions, list) or not versions:
        return "Incomplete gallery metadata"
    if not set(map(str, versions)).intersection(map(str, version_ids)):
        return "Gallery scope mismatch"
    return None


def provenance(item, version_ids, target_type, target_id, endpoint):
    name, uid = creator(item)
    return {"image_id": str(item["id"]), "post_id": str(item["postId"]) if item.get("postId") else None,
            "username": name, "creator_id": uid, "rating": item.get("browsingLevel", item.get("nsfwLevel")),
            "model_id": str(target_id) if target_type == "model" else
                        str(item["modelId"]) if item.get("modelId") else None,
            "model_version_ids": sorted(set(map(str, item.get("modelVersionIds") or [])).intersection(map(str, version_ids))),
            "source": endpoint, "membership_confirmed": True}


def init_provenance(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS gallery_provenance (
        target_type TEXT NOT NULL, target_value TEXT NOT NULL, image_id TEXT NOT NULL,
        quality TEXT NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY (target_type, target_value, image_id, quality))""")


def record_provenance(connection, context, quality, records):
    if not context or ":" not in context:
        return
    target_type, target_id = context.split(":", 1)
    connection.executemany(
        "INSERT OR REPLACE INTO gallery_provenance VALUES (?, ?, ?, ?, ?)",
        [(target_type, target_id, r["image_id"], quality, json.dumps(r)) for r in records],
    )
    connection.commit()
