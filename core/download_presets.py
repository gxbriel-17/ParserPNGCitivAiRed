"""Portable download presets contain only explicitly allowed settings."""
from core.filter_profiles import valid_profile_name, validate_profile
from core.settings_store import _validate_settings

FILTER_KEYS = {"orientation", "gender", "strict_gender", "require_meta", "skip_buzz",
               "skip_author_blacklist", "verify_existing_posts", "min_width", "min_height",
               "min_reactions", "browsing_levels", "include_words", "exclude_words"}
EXTRA_KEYS = {"quality", "sort", "period", "image_limit", "version_distribution", "base_models",
              "username", "tag_ids", "workers", "adaptive_workers", "save_meta", "create_zip"}
KEYS = FILTER_KEYS | EXTRA_KEYS


def validate_preset(raw):
    if not isinstance(raw, dict):
        raise ValueError("Некорректный пресет.")
    clean = {key: raw[key] for key in KEYS if key in raw}
    validate_profile({key: clean.get(key) for key in FILTER_KEYS})
    _validate_settings(clean)
    for key in ("adaptive_workers", "save_meta", "create_zip"):
        if key in clean and type(clean[key]) is not bool:
            raise ValueError("Некорректный флаг пресета.")
    for key in ("base_models", "username", "tag_ids"):
        if key in clean and (not isinstance(clean[key], str) or len(clean[key]) > 10000):
            raise ValueError("Некорректный параметр поиска.")
    return clean


def load_presets(raw):
    result = {}
    if isinstance(raw, dict):
        for name, value in raw.items():
            if len(result) >= 30 or not valid_profile_name(name):
                continue
            try:
                result[name.strip()] = validate_preset(value)
            except (TypeError, ValueError):
                pass
    return result
