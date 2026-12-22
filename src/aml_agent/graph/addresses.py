"""The key of an address node: two addresses that differ only in capitals, spacing or punctuation share it (OP-18)."""

import re
import unicodedata

_SEPARATORS = re.compile(r"[\W_]+")


def address_key(address: str) -> str:
    """The address in lower case with no spaces or punctuation. Abbreviations stay as written.

    Two numbers next to each other keep a space, so "Unit 1, 23 Main" and "Unit 12, 3 Main" stay different.
    """
    key = ""
    for word in _SEPARATORS.split(unicodedata.normalize("NFKC", address).casefold()):
        key += f" {word}" if key[-1:].isdigit() and word[:1].isdigit() else word
    return key
