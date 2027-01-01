from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

MALE_STRICT_CATEGORY = "Мужчины — строгий режим"


DEFAULT_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Buzz": ("buzz",),
    "Furry": ("furry", "anthro", "fursona", "kemono", "feral"),
    "Futa / Trap": ("futa", "futanari", "trap", "femboy", "shemale", "dickgirl", "intersex"),
    "Мужчины": ("male", "man", "men", "boy", "guy", "bara", "gay", "yaoi", "bishounen", "bishonen", "hunk", "daddy"),
}


@dataclass
class BlocklistCategory:
    name: str
    enabled: bool = True
    words: list[str] = field(default_factory=list)


class BlocklistConfig:
    """Categorized prompt blocklist with search, import/export, and atomic persistence."""

    def __init__(self, categories: list[BlocklistCategory] | None = None) -> None:
        self.categories: list[BlocklistCategory] = categories or []

    @classmethod
    def from_flat_list(cls, words: list[str]) -> BlocklistConfig:
        buckets: dict[str, list[str]] = {
            "Buzz": [],
            "Furry": [],
            "Futa / Trap": [],
            "Мужчины": [],
            "Анатомия / Гротеск": [],
        }
        for raw in words:
            w = str(raw).strip()
            if not w:
                continue
            low = w.lower()
            placed = False
            for cat_name, keys in DEFAULT_CATEGORY_KEYWORDS.items():
                if any(k in low for k in keys):
                    buckets[cat_name].append(w)
                    placed = True
                    break
            if not placed:
                buckets["Анатомия / Гротеск"].append(w)
        return cls([BlocklistCategory(name=k, enabled=True, words=v) for k, v in buckets.items()])

    @classmethod
    def load(cls, config_path: Path, fallback_flat_path: Path | None = None) -> BlocklistConfig:
        if config_path.exists():
            data = json.loads(config_path.read_text(encoding="utf-8"))
            cats = [
                BlocklistCategory(
                    name=str(c["name"]),
                    enabled=bool(c.get("enabled", True)),
                    words=[str(w) for w in c.get("words", []) if str(w).strip()],
                )
                for c in data.get("categories", [])
            ]
            return cls(cats)
        if fallback_flat_path and fallback_flat_path.exists():
            flat = json.loads(fallback_flat_path.read_text(encoding="utf-8"))
            if isinstance(flat, list):
                return cls.from_flat_list(flat)
        return cls.from_flat_list([])

    def save(self, config_path: Path) -> None:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = config_path.with_suffix(config_path.suffix + ".tmp")
        payload = {"categories": [asdict(c) for c in self.categories]}
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, config_path)

    def sync_flat_blocklist(self, flat_path: Path) -> None:
        words = self.active_words()
        flat_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = flat_path.with_suffix(flat_path.suffix + ".tmp")
        tmp.write_text(json.dumps(words, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, flat_path)

    def active_words(self) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for cat in self.categories:
            if not cat.enabled:
                continue
            for w in cat.words:
                low = w.strip().lower()
                if low and low not in seen:
                    seen.add(low)
                    result.append(w.strip())
        return result

    def add_category(self, name: str) -> BlocklistCategory:
        clean = name.strip()
        if not clean:
            raise ValueError("Category name cannot be empty")
        for c in self.categories:
            if c.name.lower() == clean.lower():
                return c
        cat = BlocklistCategory(name=clean, enabled=True, words=[])
        self.categories.append(cat)
        return cat

    def add_word(self, category_name: str, word: str) -> bool:
        clean = word.strip()
        if not clean:
            return False
        for c in self.categories:
            if c.name == category_name:
                if clean.lower() not in {w.lower() for w in c.words}:
                    c.words.append(clean)
                    return True
                return False
        return False

    def remove_word(self, category_name: str, word: str) -> bool:
        for c in self.categories:
            if c.name == category_name:
                before = len(c.words)
                c.words = [w for w in c.words if w != word]
                return len(c.words) < before
        return False

    def search(self, query: str) -> dict[str, list[str]]:
        q = query.strip().lower()
        out: dict[str, list[str]] = {}
        for c in self.categories:
            if not q:
                out[c.name] = list(c.words)
            else:
                matches = [w for w in c.words if q in w.lower()]
                if matches or q in c.name.lower():
                    out[c.name] = matches
        return out
