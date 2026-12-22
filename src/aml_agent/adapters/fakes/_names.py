"""The service's name rules, so the fakes match a name, count an attempt and key a fault as the kit service does."""

import difflib
import re

SCREEN_THRESHOLD = 0.82
"""The score at or above which the screening service returns an entry as a candidate."""

_SUFFIXES = frozenset({"llc", "inc", "ltd", "co", "corp", "plc", "group", "holdings", "limited", "company"})


def normalize_name(name: str) -> str:
    """Lower case, anything but letters, digits and spaces made a space, company suffixes dropped."""
    tokens = re.sub(r"[^a-z0-9 ]", " ", name.lower()).split()
    return " ".join(token for token in tokens if token not in _SUFFIXES)


def name_similarity(a: str, b: str) -> float:
    """Similarity in [0, 1] of the two normalized names with their words sorted, to three places."""
    x = " ".join(sorted(normalize_name(a).split()))
    y = " ".join(sorted(normalize_name(b).split()))
    if not x or not y:
        return 0.0
    return round(difflib.SequenceMatcher(None, x, y).ratio(), 3)
