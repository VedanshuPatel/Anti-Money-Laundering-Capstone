"""The lookup table that keeps the bank's names, accounts and email addresses out of a model call.

A known name is replaced by a placeholder such as `[[ENT-31121]]` before the call and put back after it. This hides
what the table knows. A person or an account that only free text mentions is not in it.
"""

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any

from aml_agent.contracts.documents import account_key

_PLACEHOLDER = r"\[\[[^\[\]]*\]\]"
_EMAIL = r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*"
_LABEL = re.compile(r"[\w-]+")
_CUSTOMER = "CUSTOMER-1"
_SHORTEST_ACCOUNT = 4
_ENTITY_ID = re.compile(r"ENT-[A-Za-z0-9]+")
_ENTITY_FIELDS = frozenset(
    {
        "customer_id",
        "entity_id",
        "holder_id",
        "owner_id",
        "sender_id",
        "subject_id",
        "beneficial_owners",
        "chains",
        "declared_related_parties",
        "found_through",
        "path",
    }
)


def _entity_references(value: object, field: str = "") -> Iterator[str]:
    """Read whole ID fields in the case facts. Never search prose or parse JSON embedded in it."""
    if isinstance(value, dict):
        if field in {"owners_by_entity", "listed_ownership_by_entity"}:
            yield from value.keys()
        if value.get("system") == "registry" and isinstance(record_id := value.get("record_id"), str):
            yield record_id
        for key, child in value.items():
            yield from _entity_references(child, key)
    elif isinstance(value, list):
        for item in value:
            yield from _entity_references(item, field)
    elif isinstance(value, str) and field in _ENTITY_FIELDS:
        yield value


class UnknownPlaceholder(ValueError):  # noqa: N818
    """An answer holds a placeholder that its call never had."""


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _name_pattern(spellings: list[str]) -> str:
    """One name, however its spaces fall. `spellings` differ only in capitals."""
    words = [re.escape(word) for word in spellings[0].split()]
    if len(words) == 1 and "," not in words[0]:
        # A one-word name can also be an ordinary word, so only a recorded spelling or capitals count.
        forms = [form for name in spellings for form in (name.strip(), name.strip().upper())]
        return rf"(?<!\w)(?:{'|'.join(map(re.escape, dict.fromkeys(forms)))})(?!\w)"
    return rf"(?<!\w)(?i:{r'\s+'.join(words)})(?!\w)"


def _account_pattern(key: str) -> str:
    """The account with any spaces and hyphens, as OP-23 allows."""
    return rf"(?<![\w-]){'[ -]*'.join(map(re.escape, key))}(?![\w-])"


class PiiTable:
    """What to hide for one alert.

    `parties` gives the names of each entity ID, the recorded name first. `searched` gives the spelling each was
    screened under. Each entry in `people` is a name or its spellings, recorded form first, with no entity ID.
    A name shared by two parties gets a neutral placeholder to avoid pointing to the wrong party.
    """

    def __init__(
        self,
        parties: Mapping[str, Iterable[str]],
        *,
        customer_id: str | None = None,
        searched: Mapping[str, str] | None = None,
        people: Iterable[str | tuple[str, ...]] = (),
        accounts: Iterable[str] = (),
    ) -> None:
        self.recorded: dict[str, str] = {}
        """The spelling that each label's own placeholder stands for."""
        self._names: dict[str, str] = {}
        self._accounts: dict[str, str] = {}
        self._spellings: dict[str, list[str]] = {}
        self._search_words: list[str] = []
        labels = {key: key if _LABEL.fullmatch(key) else f"PARTY-{n}" for n, key in enumerate(parties, 1)}
        self._document_labels: dict[str, str] = {}
        for n, (entity_id, names) in enumerate(parties.items(), 1):
            label = labels[entity_id]
            if entity_id == customer_id:
                self._document_labels[label] = _CUSTOMER
            elif label == _CUSTOMER:
                # An unrelated registry ID can look like the role or its replacement.
                while f"PARTY-{n}" in labels.values():
                    n += 1
                self._document_labels[label] = f"PARTY-{n}"
            for name in filter(str.strip, names):
                self._add(label, name)
                self._spellings.setdefault(_key(name), []).append(name)
        for entity_id, name in (searched or {}).items():
            if not name.strip() or entity_id not in labels:
                continue
            self._add(labels[entity_id], name)
            if len(name.split()) > 1:
                self._spellings.setdefault(_key(name), []).append(name)
            else:
                self._search_words.append(name)
        for person in people:
            forms = (person,) if isinstance(person, str) else person
            if not forms or not forms[0].strip() or _key(forms[0]) in self._names:
                continue
            label = f"PERSON-{self._count('PERSON') + 1}"
            for name in filter(str.strip, forms):
                self._add(label, name)
                self._spellings.setdefault(_key(name), []).append(name)
        for account in accounts:
            key = account_key(account)
            if len(key) >= _SHORTEST_ACCOUNT and key not in self._accounts:
                label = f"ACCOUNT-{len(self._accounts) + 1}"
                self._accounts[key], self.recorded[label] = label, account
        self._pattern = self._compile()

    def _count(self, kind: str) -> int:
        return sum(label.startswith(f"{kind}-") for label in self.recorded)

    def _add(self, label: str, name: str) -> None:
        holder = self._names.setdefault(_key(name), label)
        if holder == label:
            self.recorded.setdefault(label, name)
        elif not holder.startswith("NAME-"):
            neutral = f"NAME-{self._count('NAME') + 1}"
            self._names[_key(name)], self.recorded[neutral] = neutral, name

    def _compile(self) -> re.Pattern[str]:
        # The longest name first, so that a company is never taken for a shorter one it begins with.
        names = [
            _name_pattern(self._spellings[key]) for key in sorted(self._spellings, key=lambda key: (-len(key), key))
        ]
        # One word that was searched, such as `clear`, may be a result elsewhere. Hide it only in a list of attempts.
        words = [rf"(?<!\w){re.escape(word)}(?= #\d)" for word in dict.fromkeys(self._search_words)]
        accounts = [_account_pattern(key) for key in sorted(self._accounts, key=lambda key: (-len(key), key))]
        return re.compile("|".join((_PLACEHOLDER, _EMAIL, *names, *words, *accounts)))

    def label_of(self, found: str) -> str | None:
        return self._names.get(_key(found)) or self._accounts.get(account_key(found))

    def masker(self, *, document: bool = False) -> "Masker":
        """Document readers need the customer's role. Other calls link names to structured entity IDs."""
        return Masker(self, self._pattern, self._document_labels if document else {})


class Masker:
    """Masks one call and restores its answer. Each spelling has its own placeholder, so a quote comes back exactly."""

    def __init__(self, table: PiiTable, pattern: re.Pattern[str], labels: Mapping[str, str]) -> None:
        self._table, self._pattern = table, pattern
        self._labels = labels
        self._originals: dict[str, str] = {}
        self._entity_ids: set[str] = set()
        self._placeholders: dict[str, str] = {}
        self._used: dict[str, int] = {}

    def mask(self, text: str, *, case_facts: bool = False) -> str:
        """Our own JSON is masked value by value, because a name can be written differently inside it."""
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        # A bank document that happens to be JSON must keep its own layout, or its quotes would no longer match.
        if isinstance(data, dict | list | str) and json.dumps(data, ensure_ascii=False) == text:
            masked = on_strings(data, self._mask)
            if case_facts and isinstance(masked, dict):
                for section in ("alert", "flow", "ownership", "screening", "kyc"):
                    refs = _entity_references(masked.get(section))
                    self._entity_ids.update(ref for ref in refs if _ENTITY_ID.fullmatch(ref))
            return json.dumps(masked, ensure_ascii=False)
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
        label = self._labels.get(label, label)
        self._originals.setdefault(f"[[{label}]]", recorded)
        if found == recorded:
            return f"[[{label}]]"
        self._used[label] = self._used.get(label, 1) + 1
        return f"[[{label}#{self._used[label]}]]"

    def _next(self, kind: str) -> str:
        self._used[kind] = self._used.get(kind, 0) + 1
        return f"[[{kind}-{self._used[kind]}]]"

    def _original(self, match: re.Match[str]) -> str:
        if match[0] in self._originals:
            return self._originals[match[0]]
        # A model may bracket a bare ID like a masked name. It can only get the same ID back.
        entity_id = match[0][2:-2]
        if entity_id in self._entity_ids:
            return entity_id
        raise UnknownPlaceholder("The answer holds a placeholder that is not in its call")


def on_strings(value: Any, change: Callable[[str], str]) -> Any:
    """Apply `change` to every string value. Keys stay: they are our field names and record IDs."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, dict):
        return {key: on_strings(item, change) for key, item in value.items()}
    if isinstance(value, list):
        return [on_strings(item, change) for item in value]
    return value
