"""Shared name normalization for comparing people and entities across documents and news articles."""

import re
import unicodedata

_HONORIFICS = re.compile(r"^(?:(?:mr|mrs|ms|miss|mx|dr|prof|sir|dame)\s+)+", re.IGNORECASE)
_NON_GIVEN_SUFFIXES = frozenset(
    {
        "jr",
        "sr",
        "ii",
        "iii",
        "iv",
        "v",
        "phd",
        "ph d",
        "md",
        "m d",
        "esq",
        "cpa",
        "cfa",
        "jd",
        "j d",
        "mba",
        "ltd",
        "llc",
        "inc",
        "corp",
        "plc",
        "lp",
        "llp",
        "gmbh",
        "sa",
        "sarl",
        "s a r l",
    }
)


def fold_text(text: str) -> str:
    """Fold case, accents, and repeated whitespace while preserving punctuation."""
    letters = unicodedata.normalize("NFD", text.casefold())
    return " ".join("".join(ch for ch in letters if not unicodedata.combining(ch)).split())


def normalize_entity_name(name: str) -> str:
    """Fold accents, punctuation and spacing without stripping honorifics (safe for companies)."""
    return " ".join(fold_text(name).replace(",", " ").replace(".", " ").split())


def normalize_person_name(name: str) -> str:
    """Normalize a person's name for comparison, flipping 'Surname, Given' and stripping leading honorifics."""
    parts = fold_text(name).split(",")
    if len(parts) == 2:
        left = " ".join(parts[0].replace(".", " ").split())
        right = " ".join(parts[1].replace(".", " ").split())
        if left and right and right not in _NON_GIVEN_SUFFIXES and not any(ch.isdigit() for ch in right):
            left = _HONORIFICS.sub("", left)
            return _HONORIFICS.sub("", f"{right} {left}").strip()
    return _HONORIFICS.sub("", normalize_entity_name(name))
