"""Company endings for an additional article query. Never used to score names."""

import re
from functools import cached_property
from pathlib import Path

from pydantic import field_validator

from aml_agent.contracts import Contract
from aml_agent.policy._toml import Written, load_toml

_DEFAULT = Path(__file__).resolve().parents[3] / "config" / "company_suffixes.toml"


def _key(text: str) -> str:
    return re.sub(r"[\s.,]+", "", text).casefold()


class CompanySuffixes(Contract):
    suffixes: tuple[Written, ...]
    common_words: frozenset[Written] = frozenset()

    @field_validator("common_words")
    @classmethod
    def _common_words(cls, values: frozenset[str]) -> frozenset[str]:
        return frozenset(word.casefold() for word in values)

    @field_validator("suffixes")
    @classmethod
    def _check(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        keys = set()
        for value in values:
            key = _key(value)
            if not re.fullmatch(r"[a-z0-9&()/\-]+", key) or len(re.findall("[a-z]", key)) < 2:
                raise ValueError(f"Expected a literal company ending, got {value!r}")
            if key in keys:
                raise ValueError(f"Duplicate company ending {value!r}")
            keys.add(key)
        if not keys:
            raise ValueError("At least one company ending is required")
        return values

    @cached_property
    def _keys(self) -> frozenset[str]:
        return frozenset(map(_key, self.suffixes))

    @cached_property
    def _longest(self) -> int:
        return max(map(len, self._keys))

    def stem(self, name: str) -> str | None:
        """Strip one longest ending at a word boundary, preserving the original spelling of the stem."""
        start = None
        for word in reversed(list(re.finditer(r"[^\s,]+", name))):
            key = _key(name[word.start() :])
            if len(key) > self._longest:
                break
            if key in self._keys:
                start = word.start()
        if start is None:
            return None
        stem = re.sub(r"[\s,]+$", "", name[:start])
        if len(stem) < 3 or stem.casefold().strip(".") in self.common_words:
            return None
        return stem


def load_company_suffixes(path: Path | str = _DEFAULT) -> CompanySuffixes:
    return load_toml(path, CompanySuffixes)
