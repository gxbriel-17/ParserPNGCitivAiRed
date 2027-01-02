"""Named download parameter presets with versioned validation and secret stripping (Issue #22)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from core.settings_store import _validate_settings

PRESET_SCHEMA_VERSION = 1
EXCLUDED_PRESET_KEYS = {
    "api_key", "civitai_api_key", "apikey",
    "url", "output", "batch_source", "batch_destination",
    "_schema_version",
}
PRESET_ALLOWED_KEYS = {
    "quality", "sort", "period", "version_distribution", "image_limit", "workers",
    "browsing_levels", "orientation", "gender", "min_width", "min_height",
    "min_reactions", "require_meta", "skip_buzz", "skip_author_blacklist",
    "verify_existing_posts", "include_words", "exclude_words", "base_models", "tag_ids",
}


def sanitize_preset_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and strip secrets/URLs/paths from a preset payload."""
    if not isinstance(raw, dict):
        raise ValueError("Пресет должен быть JSON-объектом.")
    filtered = {
        k: v for k, v in raw.items()
        if k in PRESET_ALLOWED_KEYS and str(k).casefold().replace("-", "_") not in EXCLUDED_PRESET_KEYS
    }
    validated = _validate_settings(filtered)
    validated.pop("_schema_version", None)
    return {k: v for k, v in validated.items() if k in PRESET_ALLOWED_KEYS}


class PresetStore:
    """Atomic JSON store for named download parameter presets."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.presets: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> dict[str, dict[str, Any]]:
        if not self.path.is_file():
            self.presets = {}
            return self.presets
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("_schema_version") not in {None, 1}:
            raise ValueError("Неподдерживаемая версия файла пресетов.")
        loaded: dict[str, dict[str, Any]] = {}
        entries = raw.get("presets", {})
        if not isinstance(entries, dict):
            raise ValueError("Повреждённый формат списка пресетов.")
        for name, cfg in entries.items():
            clean_name = str(name).strip()
            if clean_name:
                loaded[clean_name] = sanitize_preset_payload(cfg)
        self.presets = loaded
        return self.presets

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"_schema_version": PRESET_SCHEMA_VERSION, "presets": self.presets}
        temp_path: Path | None = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=self.path.parent,
                prefix=f".{self.path.name}.", suffix=".tmp", delete=False,
            ) as tmp:
                temp_path = Path(tmp.name)
                json.dump(payload, tmp, ensure_ascii=False, indent=2)
                tmp.write("\n")
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(temp_path, self.path)
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink()

    def list_names(self) -> list[str]:
        return sorted(self.presets.keys(), key=str.casefold)

    def get(self, name: str) -> dict[str, Any] | None:
        cfg = self.presets.get(name.strip())
        return dict(cfg) if cfg is not None else None

    def save_preset(self, name: str, settings: dict[str, Any]) -> dict[str, Any]:
        clean = name.strip()
        if not clean:
            raise ValueError("Имя пресета не может быть пустым.")
        validated = sanitize_preset_payload(settings)
        self.presets[clean] = validated
        self._save()
        return dict(validated)

    def rename_preset(self, old_name: str, new_name: str) -> None:
        old_clean, new_clean = old_name.strip(), new_name.strip()
        if old_clean not in self.presets:
            raise KeyError(f"Пресет не найден: {old_clean}")
        if not new_clean:
            raise ValueError("Новое имя пресета не может быть пустым.")
        if new_clean != old_clean and new_clean in self.presets:
            raise ValueError(f"Пресет '{new_clean}' уже существует.")
        self.presets[new_clean] = self.presets.pop(old_clean)
        self._save()

    def delete_preset(self, name: str) -> bool:
        clean = name.strip()
        if clean not in self.presets:
            return False
        del self.presets[clean]
        self._save()
        return True

    def export_preset(self, name: str, destination: Path) -> Path:
        cfg = self.get(name)
        if cfg is None:
            raise KeyError(f"Пресет не найден: {name}")
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        payload = {"_schema_version": PRESET_SCHEMA_VERSION, "name": name.strip(), "settings": cfg}
        dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return dest

    def import_preset(self, source: Path, *, fallback_name: str | None = None) -> tuple[str, dict[str, Any]]:
        src = Path(source)
        raw = json.loads(src.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("_schema_version") not in {None, 1}:
            raise ValueError("Неподдерживаемая версия импортируемого пресета.")
        name = str(raw.get("name") or fallback_name or src.stem).strip()
        settings = raw.get("settings", raw)
        saved = self.save_preset(name, settings)
        return name, saved

    def is_modified(self, name: str, current_settings: dict[str, Any]) -> bool:
        cfg = self.get(name)
        if cfg is None:
            return False
        current = sanitize_preset_payload(current_settings)
        return any(current.get(k) != v for k, v in cfg.items())
