"""Atomic local storage for the desktop batch queue."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from core.civitai_url import parse_civitai_model_url


def load_batch_queue(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("items"), list):
        raise ValueError("Неподдерживаемый формат очереди.")
    items = []
    seen = set()
    for row in data["items"]:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            raise ValueError("Некорректная запись очереди.")
        model_id, version_id, url = parse_civitai_model_url(row["url"])
        key = (model_id, version_id)
        if key in seen:
            continue
        seen.add(key)
        status = row.get("status", "pending")
        if not isinstance(status, str) or status not in {"pending", "running", "done", "failed"}:
            status = "pending"
        # A stopped application cannot resume a running subprocess.
        if status == "running":
            status = "pending"
        count = row.get("files_count", 0)
        items.append({"model_id": model_id, "version_id": version_id, "url": url,
                      "title": str(row.get("title") or "")[:300], "status": status,
                      "files_count": max(0, count) if type(count) is int else 0})
    return items


def save_batch_queue(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                prefix=".batch-queue-", suffix=".tmp", delete=False) as temp:
            temp_path = Path(temp.name)
            json.dump({"version": 1, "items": items}, temp, ensure_ascii=False, indent=2)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()
