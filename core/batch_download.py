"""Batch plan discovery and durable progress for a separate output directory."""
from __future__ import annotations

import json
import hashlib
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from core.civitai_url import parse_civitai_model_url
from core.durable_json import recover_json, save_with_backup

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}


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


def validate_manifest(data) -> dict:
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("completed"), dict):
        raise ValueError("Неверный файл состояния пакетной загрузки.")
    for record in data["completed"].values():
        if (not isinstance(record, dict) or type(record.get("files")) is not int
                or record["files"] < 0 or not isinstance(record.get("url"), str)):
            raise ValueError("Повреждена запись модели в состоянии пакетной загрузки.")
        images = record.get("images")
        if images is not None and (
            not isinstance(images, dict)
            or any(
                not isinstance(k, str)
                or not isinstance(v, dict)
                or type(v.get("size")) is not int
                or v["size"] < 0
                or not isinstance(v.get("sha256"), str)
                for k, v in images.items()
            )
        ):
            raise ValueError("Повреждён снимок файлов в состоянии пакетной загрузки.")
    if not isinstance(data.get("in_progress", {}), dict) or any(
        not isinstance(v, dict) or type(v.get("primary")) is not int or v["primary"] < 0
        for v in data.get("in_progress", {}).values()
    ):
        raise ValueError("Повреждён прогресс пакетной загрузки.")
    return data


def load_manifest(destination: Path, *, warnings: list[str] | None = None) -> dict:
    path = destination / ".civitai-batch.json"
    data = recover_json(path, validate_manifest, warnings if warnings is not None else [])
    return data if data is not None else {"version": 1, "completed": {}}


def quarantine_corrupt_manifest(destination: Path) -> Path | None:
    """Move a corrupt batch manifest aside with a timestamped backup name."""
    path = destination / ".civitai-batch.json"
    if not path.is_file():
        return None
    backup = destination / f".civitai-batch.corrupt.{int(time.time())}.json"
    os.replace(path, backup)
    return backup


def image_snapshot(folder: Path) -> dict:
    """Record verified files for durable batch resume."""
    from core.validator import validate_image_file
    result = {}
    for path in folder.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        valid, reason = validate_image_file(path)
        if not valid:
            raise ValueError(f"Повреждённое изображение: {path} ({reason})")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        result[path.relative_to(folder).as_posix()] = {"size": path.stat().st_size, "sha256": digest.hexdigest()}
    return result


def batch_record_valid(folder: Path, record: dict) -> bool:
    snapshot = record.get("images")
    if not folder.is_dir() or not isinstance(snapshot, dict):
        return False
    try:
        current = image_snapshot(folder)
        return len(snapshot) == record["files"] and all(current.get(k) == v for k, v in snapshot.items())
    except (OSError, ValueError):
        return False


def inspect_recovery_folder(destination: Path, folder: Path) -> dict:
    """Read-only evidence for recovery. File counts cannot establish primary quota."""
    from core.validator import validate_image_file
    folder = folder.resolve()
    verified = 0
    if folder.is_dir():
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
                valid, _ = validate_image_file(path)
                verified += bool(valid)
    tracked = 0
    database = destination / ".batch-tracking.sqlite3"
    if database.is_file():
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(tracked_images)")}
            if "path" in columns:
                for (raw_path,) in connection.execute("SELECT path FROM tracked_images WHERE path IS NOT NULL"):
                    try:
                        path = Path(raw_path).resolve()
                        path.relative_to(folder)
                    except (ValueError, OSError):
                        continue
                    if path.is_file() and validate_image_file(path)[0]:
                        tracked += 1
    return {"verified_files": verified, "tracked_files": tracked, "primary_known": False}


def save_manifest(destination: Path, data: dict) -> None:
    path = destination / ".civitai-batch.json"
    save_with_backup(path, data, validate_manifest)
