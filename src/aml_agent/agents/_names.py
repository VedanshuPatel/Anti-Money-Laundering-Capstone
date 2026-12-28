"""Shared name normalization and pairwise comparison for people and entities across documents and news articles."""

import re
import unicodedata
from collections.abc import Callable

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


def _flip_surname_first(name: str) -> str | None:
    """Return 'given surname' for a single-comma 'Surname, Given' string, or None."""
    parts = fold_text(name).split(",")
    if len(parts) != 2:
        return None
    left = " ".join(parts[0].replace(".", " ").split())
    right = " ".join(parts[1].replace(".", " ").split())
    if not left or not right:
        return None
    left = _HONORIFICS.sub("", left)
    return _HONORIFICS.sub("", f"{right} {left}").strip()


def person_names_match(left: str, right: str, compare: Callable[[str, str], bool]) -> bool:
    """Compare two person names, trying a 'Surname, Given' flip only if the direct normalized comparison fails."""
    norm_left, norm_right = normalize_person_name(left), normalize_person_name(right)
    if compare(norm_left, norm_right):
        return True
    flipped_left, flipped_right = _flip_surname_first(left), _flip_surname_first(right)
    if flipped_left is None and flipped_right is None:
        return False
    return compare(flipped_left or norm_left, flipped_right or norm_right)
