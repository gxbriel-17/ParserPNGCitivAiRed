"""Shared positive-prompt matching and character marker rules."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache


def normalize_prompt(value: str) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"\s+", " ", re.sub(r"[_\-\u2010-\u2015]+", " ", value)).strip()


def positive_prompt(value: str) -> str:
    return re.split(r"(?im)\bnegative\s+prompt\s*:", str(value or ""), maxsplit=1)[0]


def safe_label(value: str) -> str:
    """Keep diagnostic labels on one line and redact token-like secrets."""
    value = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value)).replace(" · ", " / ")
    value = re.sub(r"\b[A-Za-z0-9_-]{32,}\b", "[redacted]", value)
    return value.strip()[:80]


@lru_cache(maxsize=8192)
def _term_pattern(term: str):
    normalized = normalize_prompt(term)
    if not normalized:
        return None
    phrase = r"\s+".join(re.escape(word) for word in normalized.split())
    # Count prefixes such as 1girl and 2boys are common tag syntax.
    return re.compile(r"(?<!\w)(?:[0-9]+)?" + phrase + r"(?!\w)")


def matching_term(prompt: str, terms) -> str | None:
    normalized = normalize_prompt(prompt)
    for term in terms:
        pattern = _term_pattern(str(term))
        if pattern and pattern.search(normalized):
            return str(term)
    return None


def _counted(base):
    return tuple(f"{n}{word}" for n in range(1, 7) for word in base)


FEMALE_MARKERS = (
    "girl", "girls", "female", "woman", "women", "lady", "ladies",
    *_counted(("girl", "girls", "woman", "women", "female")),
)
MALE_MARKERS = (
    "boy", "boys", "male", "man", "men", "guy", "guys",
    *_counted(("boy", "boys", "man", "men", "male")),
)
_STYLE = re.compile(r"(?<!\w)(?:male|female) gaze(?!\w)")


def gender_state(prompt: str) -> str:
    text = _STYLE.sub(" ", normalize_prompt(positive_prompt(prompt)))
    female = matching_term(text, FEMALE_MARKERS) is not None
    male = matching_term(text, MALE_MARKERS) is not None
    return "mixed" if female and male else "female" if female else "male" if male else "unknown"


def gender_rejection(state: str, mode: str, strict: bool) -> str | None:
    if mode == "any":
        return None
    wanted = "female" if mode == "female_only" else "male"
    opposite = "male" if wanted == "female" else "female"
    if state == "mixed":
        return "mixed"
    if state == opposite:
        return "opposite"
    if strict and state == "unknown":
        return "unknown"
    return None


def blacklist_match(prompt: str, categories) -> tuple[str, str] | None:
    normalized = normalize_prompt(prompt)
    without_style = _STYLE.sub(" ", normalized)
    for category in categories:
        if category.get("enabled", True):
            for word in category.get("words", ()):
                # A bare gender tag in an idiom describes the view, not a character.
                text = without_style if normalize_prompt(word) in {"male", "female"} else normalized
                pattern = _term_pattern(str(word))
                if pattern and pattern.search(text):
                    return str(category["name"]), str(word)
    return None
