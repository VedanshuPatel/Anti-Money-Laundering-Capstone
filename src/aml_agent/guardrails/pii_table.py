"""The lookup table that keeps the bank's names, accounts and email addresses out of a model call.

A known name is replaced by a placeholder such as `[[ENT-31121]]` before the call and put back after it. This hides
what the table knows. A person or an account that only free text mentions is not in it.
"""

import json
import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from aml_agent.contracts.documents import account_key

_PLACEHOLDER = r"\[\[[^\[\]]*\]\]"
_EMAIL = r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*"
_LABEL = re.compile(r"[\w-]+")
_SHORTEST_ACCOUNT = 4


class UnknownPlaceholder(ValueError):  # noqa: N818
    """An answer holds a placeholder that its call never had."""


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _name_pattern(name: str) -> str:
    words = [re.escape(word) for word in name.split()]
    if len(words) == 1:
        # A one-word name can also be an ordinary word, so only its own spelling or capitals count.
        body = "|".join(dict.fromkeys((words[0], re.escape(name.strip().upper()))))
        return rf"(?<!\w)(?:{body})(?!\w)"
    return rf"(?<!\w)(?i:{r'\s+'.join(words)})(?!\w)"


def _account_pattern(key: str) -> str:
    """The account with any spaces and hyphens, as OP-23 allows."""
    return rf"(?<![\w-]){'[ -]*'.join(map(re.escape, key))}(?![\w-])"


class PiiTable:
    """What to hide for one alert.

    `parties` gives the names of each entity ID, the recorded name first. `people` are names with no entity ID.
    A name that two parties share gets a neutral placeholder, so it never points to the wrong one.
    """

    def __init__(
        self, parties: Mapping[str, Iterable[str]], *, people: Iterable[str] = (), accounts: Iterable[str] = ()
    ) -> None:
        self.recorded: dict[str, str] = {}
        """The spelling that each label's own placeholder stands for."""
        self._names: dict[str, str] = {}
        self._accounts: dict[str, str] = {}
        shared = 0
        for n, (entity_id, names) in enumerate(parties.items(), 1):
            label = entity_id if _LABEL.fullmatch(entity_id) else f"PARTY-{n}"
            for name in filter(str.strip, names):
                key = _key(name)
                holder = self._names.setdefault(key, label)
                if holder == label:
                    self.recorded.setdefault(label, name)
                elif not holder.startswith("NAME-"):
                    shared += 1
                    self._names[key] = f"NAME-{shared}"
                    self.recorded[f"NAME-{shared}"] = name
        for name in filter(str.strip, people):
            if _key(name) not in self._names:
                label = f"PERSON-{sum(item.startswith('PERSON-') for item in self.recorded) + 1}"
                self._names[_key(name)], self.recorded[label] = label, name
        for account in accounts:
            key = account_key(account)
            if len(key) >= _SHORTEST_ACCOUNT and key not in self._accounts:
                label = f"ACCOUNT-{len(self._accounts) + 1}"
                self._accounts[key], self.recorded[label] = label, account
        self._spellings = [name for names in parties.values() for name in names] + list(people)
        self._pattern = self._compile()

    def _compile(self) -> re.Pattern[str]:
        # The longest name first, so that a company is never taken for a shorter one it begins with.
        spellings = {_key(name): name for name in self._spellings if name.strip()}
        names = [_name_pattern(spellings[key]) for key in sorted(spellings, key=lambda key: (-len(key), key))]
        accounts = [_account_pattern(key) for key in sorted(self._accounts, key=lambda key: (-len(key), key))]
        return re.compile("|".join((_PLACEHOLDER, _EMAIL, *names, *accounts)))

    def label_of(self, found: str) -> str | None:
        return self._names.get(_key(found)) or self._accounts.get(account_key(found))

    def masker(self) -> "Masker":
        """A new one for each model call."""
        return Masker(self, self._pattern)


class Masker:
    """Masks one call and restores its answer. Each spelling has its own placeholder, so a quote comes back exactly."""

    def __init__(self, table: PiiTable, pattern: re.Pattern[str]) -> None:
        self._table, self._pattern = table, pattern
        self._originals: dict[str, str] = {}
        self._placeholders: dict[str, str] = {}
        self._used: dict[str, int] = {}

    def mask(self, text: str) -> str:
        """Our own JSON is masked value by value, because a name can be written differently inside it."""
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        # A bank document that happens to be JSON must keep its own layout, or its quotes would no longer match.
        if isinstance(data, dict | list) and json.dumps(data, ensure_ascii=False) == text:
            return json.dumps(on_strings(data, self._mask), ensure_ascii=False)
        return self._mask(text)

    def restore(self, value: Any) -> Any:
        """The answer with every placeholder put back. Raises `UnknownPlaceholder` on one the call didn't have."""
        return on_strings(value, lambda text: re.sub(_PLACEHOLDER, self._original, text))

    def _mask(self, text: str) -> str:
        return self._pattern.sub(lambda match: self._placeholder(match[0]), text)

    def _placeholder(self, found: str) -> str:
        if found not in self._placeholders:
            self._placeholders[found] = self._new(found)
            self._originals[self._placeholders[found]] = found
        return self._placeholders[found]

    def _new(self, found: str) -> str:
        if found.startswith("[["):
            # The source itself holds something like a placeholder. It must not come back as a name.
            return self._next("TEXT")
        if "@" in found:
            return self._next("EMAIL")
        label = self._table.label_of(found)
        if label is None:
            return self._next("TEXT")
        recorded = self._table.recorded[label]
        self._originals.setdefault(f"[[{label}]]", recorded)
        if found == recorded:
            return f"[[{label}]]"
        self._used[label] = self._used.get(label, 1) + 1
        return f"[[{label}#{self._used[label]}]]"

    def _next(self, kind: str) -> str:
        self._used[kind] = self._used.get(kind, 0) + 1
        return f"[[{kind}-{self._used[kind]}]]"

    def _original(self, match: re.Match[str]) -> str:
        if match[0] not in self._originals:
            raise UnknownPlaceholder("The answer holds a placeholder that is not in its call")
        return self._originals[match[0]]


def on_strings(value: Any, change: Callable[[str], str]) -> Any:
    """Apply `change` to every string value. Keys stay: they are our field names and record IDs."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, dict):
        return {key: on_strings(item, change) for key, item in value.items()}
    if isinstance(value, list):
        return [on_strings(item, change) for item in value]
    return value
