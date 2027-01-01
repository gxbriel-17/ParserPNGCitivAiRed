from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from .prompt_filters import normalize_prompt

MALE_STRICT_CATEGORY = "Мужчины — строгий режим"

# The strict category is an optional blacklist of additional character tags.
# It is independent of the gender classifier and disabled by default.
DEFAULT_CATEGORIES = {
    "Buzz / реклама": ("buzz", "need buzz", "buzzing"),
    "Мужские персонажи": ("male", "males", "man", "men", "boy", "boys", "guy", "guys", "1boy", "2boys", "3boys", "4boys", "5boys", "6+boys", "multiple boys", "male romance", "gay man", "boys love", "shounen ai"),
    "Мужская анатомия": ("penis", "penises", "scrotum", "testicles", "male genitalia", "male genitals", "erect penis", "veiny penis", "huge penis", "large penis", "bulging penis", "crotch bulge", "male bulge", "phallus"),
    "Femboy / Trap": ("femboy", "femboys", "fem boy", "otokonoko", "otoko no ko", "crossdresser", "crossdressing", "cross dressing", "reverse trap", "femboy cock", "genderbend", "gender bender", "gender bend", "gender swap", "genderswap", "gender transformation", "rule 63", "male to female", "feminine male", "feminine man", "feminine boy"),
    "Futanari": ("futanari", "futa", "futanari girl", "futanari female", "futa girl", "futa on female", "futa with futa", "dickgirl", "dick girl", "female with penis", "woman with penis", "penis on female", "female penis", "girl with penis", "girl with a penis", "penis girl", "newhalf", "new half"),
    "Furry": ("furry", "furries", "anthro", "fursona", "kemono", "anthropomorphic animal", "anthro wolf", "anthro fox", "anthro cat", "anthro dog", "animal humanoid", "furry art", "furry character", "furry humanoid", "feral furry", "beastman", "beastwoman", "beastfolk", "animal snout", "wolf humanoid", "canine humanoid", "feline humanoid"),
    "Scalie / рептилии": ("scalie", "scalies", "reptile humanoid", "reptilian humanoid", "anthro lizard", "lizardfolk", "lizard man", "lizard girl"),
    "Динозавры": ("dinosaur", "dinosaurs", "dino", "raptor", "velociraptor", "tyrannosaurus", "t rex", "triceratops", "spinosaurus", "stegosaurus", "ankylosaurus"),
    "Драконы": ("dragon", "dragons", "dragon girl", "dragon boy", "dragon humanoid", "anthro dragon", "dragonkin", "draconic"),
    "Гротеск / гипертрофированная анатомия": ("body horror", "guro", "gore", "dismemberment", "mutilation", "hyper anatomy", "hyper muscular", "hypermuscular", "muscle growth", "muscle inflation", "muscle fetish", "hyper muscle", "hyper proportions", "exaggerated anatomy", "belly inflation", "body inflation", "extreme proportions", "oversized muscles", "gigantic muscles", "hyper belly", "gigantic nipples", "enormous nipples", "oversized nipples", "hyper nipples", "macro fetish"),
    "Другие нежелательные темы": ("zoophilia", "bestiality", "coprophilia", "feces", "defecation", "scat", "necrophilia", "corpse fetish", "parasitic infestation", "vomiting", "weight gain fetish", "fat fetish"),
    "Прочее": (),
    MALE_STRICT_CATEGORY: ("bara", "bishounen", "bishonen", "male focus", "male only", "male protagonist", "male character", "muscular male", "gentleman", "hunk"),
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
        buckets: dict[str, list[str]] = {name: [] for name in DEFAULT_CATEGORIES}
        lookup = {normalize_prompt(word): name for name, terms in DEFAULT_CATEGORIES.items() for word in terms}
        for raw in words:
            w = str(raw).strip()
            if not w:
                continue
            buckets[lookup.get(normalize_prompt(w), "Прочее")].append(w)
        strict_was_active = bool(buckets[MALE_STRICT_CATEGORY])
        return cls([BlocklistCategory(name=k, enabled=k != MALE_STRICT_CATEGORY or strict_was_active,
                    words=v or (list(DEFAULT_CATEGORIES[k]) if k == MALE_STRICT_CATEGORY else []))
                    for k, v in buckets.items()])

    @classmethod
    def defaults(cls) -> BlocklistConfig:
        return cls([BlocklistCategory(name, name != MALE_STRICT_CATEGORY, list(words))
                    for name, words in DEFAULT_CATEGORIES.items()])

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
            # Preserve every saved category and its enabled state. New groups are
            # opt-in for existing users so an upgrade cannot silently filter more.
            present = {c.name for c in cats}
            cats.extend(BlocklistCategory(name, False, list(words))
                        for name, words in DEFAULT_CATEGORIES.items() if name not in present)
            for cat in cats:
                if cat.name == MALE_STRICT_CATEGORY and not cat.words:
                    cat.words = list(DEFAULT_CATEGORIES[MALE_STRICT_CATEGORY])
            return cls(cats)
        if fallback_flat_path and fallback_flat_path.exists():
            flat = json.loads(fallback_flat_path.read_text(encoding="utf-8"))
            if isinstance(flat, list):
                config = cls.from_flat_list(flat)
                bundled = [word for words in DEFAULT_CATEGORIES.values() for word in words]
                if flat == bundled:
                    # The shipped flat list also contains the optional strict
                    # category for legacy clients. Preserve custom flat lists.
                    next(c for c in config.categories if c.name == MALE_STRICT_CATEGORY).enabled = False
                return config
        return cls.defaults()

    def save_active_categories(self, path: Path) -> None:
        """Pass category names to the engine along with active terms."""
        BlocklistConfig([c for c in self.categories if c.enabled]).save(path)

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
