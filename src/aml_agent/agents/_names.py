"""Shared name normalization for comparing people and entities across documents and news articles."""

import re
import unicodedata

_HONORIFICS = re.compile(r"^(?:(?:mr|mrs|ms|miss|mx|dr|prof|sir|dame)\s+)+", re.IGNORECASE)


def fold_text(text: str) -> str:
    """Fold case, accents, and repeated whitespace while preserving punctuation."""
    letters = unicodedata.normalize("NFD", text.casefold())
    return " ".join("".join(ch for ch in letters if not unicodedata.combining(ch)).split())


def normalize_entity_name(name: str) -> str:
    """Fold accents, punctuation and spacing without stripping honorifics (safe for companies)."""
    return " ".join(fold_text(name).replace(",", " ").replace(".", " ").split())


def normalize_person_name(name: str) -> str:
    """Normalize a person's name for comparison, stripping any leading honorifics."""
    return _HONORIFICS.sub("", normalize_entity_name(name))
