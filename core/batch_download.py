"""Batch plan discovery and durable progress for a separate output directory."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from core.civitai_url import parse_civitai_model_url

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}
MANIFEST_FILENAME = ".civitai-batch.json"
MANIFEST_BACKUP_FILENAME = ".civitai-batch.json.bak"
MANIFEST_SCHEMA_VERSION = 2


def discover_urls(source: Path) -> list[str]:
    if not source.is_dir():
        return []
    ids = set()
    for folder in source.iterdir():
        if folder.is_dir():
            match = re.search(r"\[(\d+)\]$", folder.name) or re.fullmatch(r"model[_-](\d+)", folder.name, re.I)
            if match:
                ids.add(match.group(1))
    return [f"https://civitai.com/models/{model_id}" for model_id in sorted(ids, key=int)]


def source_folder_names(source: Path) -> dict[str, str]:
    if not source.is_dir():
        return {}
    names = {}
    for folder in sorted(source.iterdir()):
        if folder.is_dir() and (match := re.fullmatch(r".+ \[(\d+)\]", folder.name)):
            names.setdefault(match.group(1), folder.name)
    return names


def model_folder_name(title: str, model_id: str) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", title).strip(" .")
    title = re.sub(r"\s+", " ", title)[:140].rstrip(" .")
    title = re.sub(r"\s*\[\d+\]$", "", title).strip(" .") or "model"
    return f"{title} [{model_id}]"


def parse_urls(text: str) -> list[tuple[str, str | None, str]]:
    result, seen = [], set()
    # Accept links copied as Markdown as well as plain URLs.
    text = re.sub(r"\[[^\]\n]*\]\((https://[^\s)]+)\)", r"\1", text)
    for value in re.split(r"[\s,;]+", text.strip()):
        if not value:
            continue
        model_id, version_id, url = parse_civitai_model_url(value)
        key = (model_id, version_id)
        if key not in seen:
            seen.add(key)
            result.append((model_id, version_id, url))
    return result


def validate_destination(source: Path, destination: Path) -> None:
    source, destination = source.resolve(), destination.resolve()
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError("Папка назначения должна находиться отдельно от исходной коллекции.")


def batch_folder(destination: Path, model_id: str, version_id: str | None, title: str | None = None) -> Path:
    if version_id:
        return destination / "Model_Version_ID_Search" / f"modelVersion_{version_id}"
    parent = destination / "Model_ID_Search"
    if parent.is_dir():
        for folder in parent.iterdir():
            if folder.is_dir() and folder.name.endswith(f" [{model_id}]"):
                return folder
    legacy = parent / f"model_{model_id}"
    if legacy.exists() or not title:
        return legacy
    return parent / model_folder_name(title, model_id)


def rename_legacy_folder(destination: Path, model_id: str, title: str) -> Path:
    parent = destination / "Model_ID_Search"
    old = parent / f"model_{model_id}"
    new = parent / model_folder_name(title, model_id)
    if not old.is_dir() or new.exists():
        raise ValueError("Исходная папка отсутствует или новое имя уже занято.")
    db_path = destination / ".batch-tracking.sqlite3"
    connection = sqlite3.connect(db_path) if db_path.is_file() else None
    moved = False
    try:
        updates = []
        if connection:
            for key, path in connection.execute("SELECT image_key, path FROM tracked_images"):
                if not path:
                    continue
                try:
                    relative = Path(path).resolve().relative_to(old.resolve())
                except ValueError:
                    continue
                updates.append((str(new.resolve() / relative), key))
            connection.execute("BEGIN IMMEDIATE")
            connection.executemany("UPDATE tracked_images SET path=? WHERE image_key=?", updates)
        old.rename(new)
        moved = True
        if connection:
            connection.commit()
        return new
    except Exception:
        if connection:
            connection.rollback()
        if moved:
            new.rename(old)
        raise
    finally:
        if connection:
            connection.close()


def count_images(folder: Path) -> int:
    if not folder.exists():
        return 0
    return sum(1 for path in folder.rglob("*") if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)


def batch_job_fingerprint(job, plan: list[tuple[str, str | None, str]]) -> str:
    """Compute a deterministic fingerprint of batch parameters and model plan (no secrets)."""
    policy = job.filter_policy
    payload = {
        "quality": job.quality,
        "sort": job.sort,
        "period": job.period,
        "version_distribution": getattr(job, "version_distribution", "balanced"),
        "image_limit": job.image_limit,
        "base_models": list(job.base_models),
        "username": job.username,
        "tag_ids": list(job.tag_ids),
        "browsing_levels": sorted(int(lvl) for lvl in policy.browsing_levels),
        "orientation": policy.orientation,
        "gender": policy.gender,
        "min_width": policy.min_width,
        "min_height": policy.min_height,
        "min_reactions": policy.min_reactions,
        "require_meta": policy.require_meta,
        "skip_prompt_blacklist": policy.skip_prompt_blacklist,
        "blocked_authors": list(policy.blocked_authors),
        "allow_unknown_rating": policy.allow_unknown_rating,
        "include_words": list(policy.include_words),
        "exclude_words": list(policy.exclude_words),
        "plan": [[m_id, v_id] for m_id, v_id, _ in plan],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _validate_manifest_data(data: object) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Неверный файл состояния пакетной загрузки.")
    version = data.get("version")
    if version not in {1, 2} or not isinstance(data.get("completed"), dict):
        raise ValueError("Неверный файл состояния пакетной загрузки.")
    for record in data["completed"].values():
        if (
            not isinstance(record, dict)
            or type(record.get("files")) is not int
            or record["files"] < 0
        ):
            raise ValueError("Повреждена запись завершённой модели в состоянии пакетной загрузки.")
    in_progress = data.get("in_progress", {})
    if not isinstance(in_progress, dict) or any(
        not isinstance(v, dict)
        or type(v.get("primary", 0)) is not int
        or v.get("primary", 0) < 0
        for v in in_progress.values()
    ):
        raise ValueError("Повреждён прогресс пакетной загрузки.")
    failed = data.get("failed", {})
    if not isinstance(failed, dict):
        raise ValueError("Повреждён список ошибок пакетной загрузки.")
    return data


def _atomic_write_manifest_file(target: Path, data: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp:
            temp_path = Path(temp.name)
            json.dump(data, temp, ensure_ascii=False, indent=2)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_path, target)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def reconstruct_manifest_from_sqlite(destination: Path) -> dict:
    """Safely reconstruct an in_progress batch manifest from SQLite and existing verified files.

    Never marks partially recovered models as completed so resume checks remaining pages without re-downloading saved files.
    """
    in_progress: dict[str, dict] = {}
    db_path = destination / ".batch-tracking.sqlite3"
    tracked_counts: dict[str, int] = {}
    if db_path.is_file():
        try:
            conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
            try:
                cols = {row[1] for row in conn.execute("PRAGMA table_info(tracked_images)")}
                if {"target_type", "target_value"}.issubset(cols):
                    for t_type, t_val, cnt in conn.execute(
                        "SELECT target_type, target_value, COUNT(DISTINCT image_id) "
                        "FROM tracked_images GROUP BY target_type, target_value"
                    ):
                        if t_type and t_val:
                            tracked_counts[f"{t_type}:{t_val}"] = int(cnt)
            finally:
                conn.close()
        except sqlite3.Error:
            pass

    for parent_name, target_prefix in (("Model_ID_Search", "model"), ("Model_Version_ID_Search", "modelVersion")):
        parent = destination / parent_name
        if not parent.is_dir():
            continue
        for folder in sorted(parent.iterdir()):
            if not folder.is_dir():
                continue
            target_id = None
            if parent_name == "Model_ID_Search":
                match = re.search(r"\[(\d+)\]$", folder.name) or re.fullmatch(r"model[_-](\d+)", folder.name, re.I)
                if match:
                    target_id = match.group(1)
            else:
                match = re.fullmatch(r"modelVersion[_-](\d+)", folder.name, re.I)
                if match:
                    target_id = match.group(1)
            if not target_id:
                continue
            key = f"{target_prefix}:{target_id}"
            file_count = count_images(folder)
            tracked = tracked_counts.get(key, 0)
            if file_count > 0 or tracked > 0:
                in_progress[key] = {
                    "primary": max(file_count, tracked),
                    "files": file_count,
                    "folder": str(folder),
                    "reconstructed": True,
                }
    return {
        "version": MANIFEST_SCHEMA_VERSION,
        "completed": {},
        "in_progress": in_progress,
        "failed": {},
    }


def load_manifest_with_recovery(destination: Path) -> tuple[dict, str | None]:
    """Load batch manifest; recover from .bak or SQLite+files if primary is missing/corrupt."""
    path = destination / MANIFEST_FILENAME
    backup_path = destination / MANIFEST_BACKUP_FILENAME

    if not path.exists():
        if backup_path.is_file():
            try:
                restored = _validate_manifest_data(json.loads(backup_path.read_text(encoding="utf-8")))
                _atomic_write_manifest_file(path, restored)
                return restored, "Состояние пакетной загрузки восстановлено из резервной копии (.bak)."
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
                pass
        if (destination / ".batch-tracking.sqlite3").is_file():
            reconstructed = reconstruct_manifest_from_sqlite(destination)
            if reconstructed["in_progress"]:
                return reconstructed, "Состояние пакетной загрузки реконструировано из SQLite и существующих файлов (незавершённые модели помечены для проверки)."
        return {"version": MANIFEST_SCHEMA_VERSION, "completed": {}, "in_progress": {}, "failed": {}}, None

    try:
        data = _validate_manifest_data(json.loads(path.read_text(encoding="utf-8")))
        return data, None
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        corrupt_path = destination / f".civitai-batch.corrupt.{time.time_ns()}.json"
        try:
            os.replace(path, corrupt_path)
        except OSError:
            pass
        if backup_path.is_file():
            try:
                restored = _validate_manifest_data(json.loads(backup_path.read_text(encoding="utf-8")))
                _atomic_write_manifest_file(path, restored)
                return restored, f"Повреждённый manifest сохранён в {corrupt_path.name}; очередь восстановлена из .bak."
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
                pass
        reconstructed = reconstruct_manifest_from_sqlite(destination)
        return reconstructed, f"Оба файла manifest повреждены; состояние безопасно реконструировано из SQLite/файлов ({len(reconstructed['in_progress'])} в работе)."


def load_manifest(destination: Path) -> dict:
    data, _ = load_manifest_with_recovery(destination)
    return data


def save_manifest(destination: Path, data: dict) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / MANIFEST_FILENAME
    backup_path = destination / MANIFEST_BACKUP_FILENAME
    if path.is_file():
        try:
            previous = _validate_manifest_data(json.loads(path.read_text(encoding="utf-8")))
            _atomic_write_manifest_file(backup_path, previous)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
            pass
    _atomic_write_manifest_file(path, data)
