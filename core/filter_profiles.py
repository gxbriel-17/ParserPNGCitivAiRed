"""Validation for locally saved filter presets."""
from __future__ import annotations

ENUMS = {
    "orientation": {"Любая", "Портрет", "Альбом", "Квадрат"},
    "gender": {"Любой", "Только девушки", "Только парни"},
}
BOOLS = {"strict_gender", "require_meta", "skip_buzz", "skip_author_blacklist", "verify_existing_posts"}
NUMBERS = {"min_width": 32768, "min_height": 32768, "min_reactions": 1000000}
LEVELS = {1, 2, 4, 8, 16}
RESERVED_NAMES = {"api_key", "civitai_api_key", "apikey"}


def valid_profile_name(name):
    return (isinstance(name, str) and 0 < len(name.strip()) <= 60
            and name.strip().casefold().replace("-", "_") not in RESERVED_NAMES)


def validate_profile(raw):
    if not isinstance(raw, dict):
        raise ValueError("Некорректный профиль фильтров.")
    result = {}
    for key, choices in ENUMS.items():
        if not isinstance(raw.get(key), str) or raw[key] not in choices:
            raise ValueError("Некорректное значение фильтра.")
        result[key] = raw[key]
    for key in BOOLS:
        if type(raw.get(key)) is not bool:
            raise ValueError("Некорректное состояние фильтра.")
        result[key] = raw[key]
    for key, maximum in NUMBERS.items():
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError("Некорректное числовое ограничение.")
        number = int(value)
        if not 0 <= number <= maximum:
            raise ValueError("Числовое ограничение вне диапазона.")
        result[key] = str(number)
    levels = raw.get("browsing_levels")
    if not isinstance(levels, list) or not levels or any(type(n) is not int or n not in LEVELS for n in levels):
        raise ValueError("Выберите хотя бы один уровень рейтинга.")
    result["browsing_levels"] = sorted(set(levels))
    for key in ("include_words", "exclude_words"):
        if not isinstance(raw.get(key), str) or len(raw[key]) > 10000:
            raise ValueError("Некорректный список слов.")
        result[key] = raw[key]
    return result


def validated_profiles(raw):
    profiles = {}
    if isinstance(raw, dict):
        for name, value in raw.items():
            if not valid_profile_name(name) or len(profiles) >= 30:
                continue
            try:
                profiles[name.strip()] = validate_profile(value)
            except (TypeError, ValueError):
                continue
    return profiles
