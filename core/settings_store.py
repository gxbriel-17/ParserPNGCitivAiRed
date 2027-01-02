"""Validated, atomic, versioned storage for local GUI settings."""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from .durable_json import recover_json


SETTINGS_SCHEMA_VERSION = 1
_TEXT_KEYS = {
    "url", "output", "quality", "sort", "period", "base_models", "username", "tag_ids",
    "orientation", "gender", "include_words", "exclude_words",
}
_BOOL_KEYS = {"require_meta", "save_meta", "create_zip", "skip_buzz", "skip_author_blacklist", "verify_existing_posts"}
_LEVELS = {1, 2, 4, 8, 16}
_ENUMS = {
    "quality": {"Оригинал (HD)", "Быстрее (SD)"},
    "sort": {"Most Reactions", "Most Comments", "Most Collected", "Newest", "Oldest", "Random"},
    "period": {"AllTime", "Year", "Month", "Week", "Day"},
    "orientation": {"Любая", "Портрет", "Альбом", "Квадрат"},
    "gender": {"Любой", "Только девушки", "Только парни"},
    "version_distribution": {"combined", "balanced", "newest"},
    "batch_version_distribution": {"combined", "balanced", "newest"},
}


def _strip_api_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _strip_api_keys(item)
            for key, item in value.items()
            if str(key).casefold().replace("-", "_") not in {"api_key", "civitai_api_key", "apikey"}
        }
    if isinstance(value, list):
        return [_strip_api_keys(item) for item in value]
    return value


def _validate_settings(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("settings root must be a JSON object")
    data = _strip_api_keys(raw)
    version = data.pop("_schema_version", 0)
    if not isinstance(version, int) or version < 0 or version > SETTINGS_SCHEMA_VERSION:
        raise ValueError(f"unsupported settings schema version: {version!r}")
    data.pop("nsfw", None)  # Legacy conflicting rating selector.
    for key in _TEXT_KEYS:
        if key in data and not isinstance(data[key], str):
            raise ValueError(f"setting {key!r} must be a string")
    for key, allowed in _ENUMS.items():
        if key in data and data[key] not in allowed:
            raise ValueError(f"setting {key!r} has an unsupported value")
    for key in _BOOL_KEYS:
        if key in data and not isinstance(data[key], bool):
            raise ValueError(f"setting {key!r} must be a boolean")
    if "workers" in data and (
        isinstance(data["workers"], bool) or not isinstance(data["workers"], int) or not 1 <= data["workers"] <= 16
    ):
        raise ValueError("setting 'workers' must be an integer from 1 to 16")
    if "browsing_levels" in data:
        levels = data["browsing_levels"]
        if not isinstance(levels, list) or not levels or any(
            isinstance(level, bool) or not isinstance(level, int) or level not in _LEVELS for level in levels
        ):
            raise ValueError("setting 'browsing_levels' must contain supported rating levels")
        data["browsing_levels"] = sorted(set(levels))
    for key in ("image_limit", "min_width", "min_height", "min_reactions"):
        if key in data:
            value = data[key]
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                raise ValueError(f"setting {key!r} must be a non-negative integer")
            try:
                numeric = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"setting {key!r} must be a non-negative integer") from exc
            if numeric < 0 or (key == "image_limit" and numeric > 100000):
                raise ValueError(f"setting {key!r} is outside the supported range")
            data[key] = str(numeric) if isinstance(value, str) else numeric
    for key, value in data.items():
        if key.startswith(("output:model:", "output:version:", "folder:model:", "folder:version:")) and not isinstance(value, str):
            raise ValueError(f"setting {key!r} must be a path string")
    data["_schema_version"] = SETTINGS_SCHEMA_VERSION
    return data


def _backup(path: Path, label: str = "bak") -> None:
    if not path.exists():
        return
    backup_path = path.with_name(f"{path.name}.{label}")
    if label == "bak":
        try:
            previous = _validate_settings(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
            return
        temp_path: Path | None = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                prefix=f".{backup_path.name}.", suffix=".tmp", delete=False,
            ) as temp:
                temp_path = Path(temp.name)
                json.dump(previous, temp, ensure_ascii=False, indent=2)
                temp.write("\n")
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(temp_path, backup_path)
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink()
    elif not backup_path.exists():
        shutil.copy2(path, backup_path)


def save_settings(path: Path, settings: dict) -> dict:
    """Atomically save validated settings and maintain a one-generation backup."""
    validated = _validate_settings(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as temp:
            temp_path = Path(temp.name)
            json.dump(validated, temp, ensure_ascii=False, indent=2)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
        _backup(path)
        os.replace(temp_path, path)
        return validated
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def load_settings(path: Path, legacy_path: Path | None = None, *, warnings: list[str] | None = None) -> dict:
    """Load settings, migrate legacy location, and preserve malformed data for diagnosis."""
    warnings = warnings if warnings is not None else []
    source = path if path.exists() or path.with_name(path.name + ".bak").exists() else legacy_path if legacy_path and legacy_path.exists() else None
    if source is None:
        return {}
    try:
        validated = recover_json(source, _validate_settings, warnings)
        if validated is None:
            return {}
        if source != path:
            save_settings(path, validated)
        return validated
    except (OSError, UnicodeError, ValueError, TypeError) as error:
        warnings.append(f"Настройки не восстановлены: {error}")
        return {}
