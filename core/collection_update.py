"""Collection discovery and durable incremental update state for saved models/versions (Issue #18)."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}
UPDATE_STATE_FILENAME = ".civitai-update.json"


@dataclass(frozen=True)
class CollectionTarget:
    key: str  # e.g. "model:123" or "modelVersion:456"
    target_type: str  # "model" | "model_version"
    model_id: str
    version_id: str | None
    url: str
    title: str
    folder: Path
    existing_files: int


def _parse_model_info(info_path: Path) -> dict[str, str]:
    parsed: dict[str, str] = {}
    if not info_path.is_file():
        return parsed
    try:
        for line in info_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            parsed[k.strip().casefold()] = v.strip()
    except OSError:
        pass
    return parsed


def _count_images(folder: Path) -> int:
    return sum(1 for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)


def discover_collection_targets(root: Path) -> list[CollectionTarget]:
    """Discover previously downloaded model/version folders under *root* without requiring URLs."""
    root = Path(root)
    if not root.is_dir():
        return []
    targets: dict[str, CollectionTarget] = {}

    for sub, t_type in (("Model_ID_Search", "model"), ("Model_Version_ID_Search", "model_version")):
        parent = root / sub
        if not parent.is_dir():
            continue
        for folder in sorted(parent.iterdir()):
            if not folder.is_dir():
                continue
            info = _parse_model_info(folder / "model_info.txt")
            model_id = info.get("model id") or ""
            version_id = info.get("version id") or None
            url = info.get("url") or ""
            title = info.get("title") or folder.name

            if t_type == "model":
                if not model_id.isdigit():
                    m = re.search(r"\[(\d+)\]$", folder.name) or re.fullmatch(r"model[_-](\d+)", folder.name, re.I)
                    if m:
                        model_id = m.group(1)
                if not model_id.isdigit():
                    continue
                if not url:
                    url = f"https://civitai.com/models/{model_id}"
                key = f"model:{model_id}"
                targets.setdefault(
                    key,
                    CollectionTarget(key, "model", model_id, None, url, title, folder, _count_images(folder)),
                )
            else:
                if not version_id or not version_id.isdigit():
                    m = re.fullmatch(r"modelVersion[_-](\d+)", folder.name, re.I)
                    if m:
                        version_id = m.group(1)
                if not version_id or not version_id.isdigit():
                    continue
                if not model_id.isdigit():
                    model_id = "0"
                if not url:
                    url = f"https://civitai.com/models/{model_id}?modelVersionId={version_id}"
                key = f"modelVersion:{version_id}"
                targets.setdefault(
                    key,
                    CollectionTarget(key, "model_version", model_id, version_id, url, title, folder, _count_images(folder)),
                )
    return list(targets.values())


def load_update_state(root: Path) -> dict:
    path = Path(root) / UPDATE_STATE_FILENAME
    if not path.is_file():
        return {"version": 1, "completed": {}, "failed": {}, "in_progress": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("version") == 1:
            data.setdefault("completed", {})
            data.setdefault("failed", {})
            data.setdefault("in_progress", {})
            return data
    except (OSError, ValueError):
        pass
    return {"version": 1, "completed": {}, "failed": {}, "in_progress": {}}


def save_update_state(root: Path, state: dict) -> None:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    target = root / UPDATE_STATE_FILENAME
    temp_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=root,
            prefix=f".{UPDATE_STATE_FILENAME}.", suffix=".tmp", delete=False,
        ) as tmp:
            temp_path = Path(tmp.name)
            json.dump(state, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(temp_path, target)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def pending_update_targets(
    targets: list[CollectionTarget],
    state: dict,
    *,
    retry_failed_only: bool = False,
) -> list[CollectionTarget]:
    """Return targets that still need updating, skipping already completed ones in current cycle."""
    completed = state.get("completed", {})
    failed = state.get("failed", {})
    if retry_failed_only:
        return [t for t in targets if t.key in failed]
    return [t for t in targets if t.key not in completed]
