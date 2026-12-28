"""The model client that keeps the bank's personal data from the model platforms.

It goes inside `TracingModelClient`, so our own trace keeps the real names as evidence (POL-RECORDS-2026) while the
platforms and the recordings only get placeholders.
"""

import itertools
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

from pydantic import ValidationError

from aml_agent.agents._names import fold_text
from aml_agent.contracts import (
    AlertDetail,
    DataBlock,
    DocumentFindings,
    Entity,
    FlowFindings,
    GuardrailViolation,
    KycProfile,
    ModelCall,
    ModelInvalidOutput,
    ModelOutput,
    ModelResult,
    Person,
    RecordParty,
)
from aml_agent.guardrails.pii_table import PiiTable, UnknownPlaceholder
from aml_agent.policy.company_suffixes import CompanySuffixes
from aml_agent.ports import ModelClient
from aml_agent.resilience.screening import normalize_name

NO_BANK_DATA = frozenset({"article_facts", "article_second_read", "preflight"})
"""The prompts that get only public news and policy text. Every other prompt is masked, also one added later."""

SENT_UNMASKED: frozenset[str] = frozenset()
"""Prompts that send the bank's real text because placeholders made them misread it. Put one here to turn masking off
for it, and record the gap in docs/security-guardrails.md section 6.1."""

POLICY_LABELS = frozenset({"policies", "policy_reference"})
"""Policy text names no customer, and its quotes are checked word for word."""

_PARTICLE = re.compile("a[flpv]|bint?|d[aeiou]|das|del|della|de[nr]|dos|el?|ibn|l[ae]|l[ao]s|of|te[nr]|van|von|y|zu")
"""The lower-case words inside a name, such as `van` and `de la`."""
_NOT_A_NAME = frozenset(
    {
        "the",
        *RecordParty,
        "accounts",
        "billing",
        "compliance",
        "controller",
        "department",
        "dept",
        "desk",
        "director",
        "finance",
        "manager",
        "office",
        "officer",
        "operations",
        "payable",
        "receivable",
        "representative",
        "secretary",
        "signatory",
        "support",
        "team",
        "treasurer",
        "treasury",
    }
)
"""Role and department words such as `The Supplier` or `Accounts Receivable` are not person names."""

_table: ContextVar[PiiTable | None] = ContextVar("pii_table", default=None)

sent_blocks: ContextVar[tuple[DataBlock, ...] | None] = ContextVar("sent_blocks", default=None)
"""The data of the last call that passed the mask, exactly as the model platforms got it, for the trace."""


@contextmanager
def masking_with(table: PiiTable) -> Iterator[None]:
    """Use this alert's table for every model call made inside. Alerts that run side by side each keep their own."""
    token = _table.set(table)
    try:
        yield
    finally:
        _table.reset(token)


class MaskingModelClient:
    """Masks each call and restores its answer, so the agents and their quote checks only see the real text."""

    def __init__(self, model: ModelClient) -> None:
        self._model = model

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        if call.prompt.prompt_id in NO_BANK_DATA | SENT_UNMASKED:
            return await self._send(call)
        table = _table.get()
        if table is None:
            raise GuardrailViolation(f"no lookup table for {call.prompt.prompt_id}: the call was not sent")
        masker = table.masker(document=call.prompt.prompt_id in {"document_facts", "document_second_read"})
        blocks = []
        for block in call.data:
            if block.label not in POLICY_LABELS:
                text = masker.mask(block.content.text, case_facts=block.label in {"case_facts", "findings"})
                block = block.model_copy(update={"content": block.content.model_copy(update={"text": text})})
            blocks.append(block)
        result = await self._send(call.model_copy(update={"data": tuple(blocks)}))
        try:
            answer = call.output_model.model_validate(masker.restore(result.parsed.model_dump(mode="json")))
        except (UnknownPlaceholder, ValidationError):
            # Neither error may carry case text into a message.
            raise ModelInvalidOutput(f"the answer to {call.prompt.prompt_id} could not be restored") from None
        return result.model_copy(update={"parsed": answer})

    async def _send[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        """The only way out. The text is noted first, so a call that fails still shows what was sent."""
        sent_blocks.set(call.data)
        return await self._model.complete(call)


def case_table(
    alert: AlertDetail,
    flow: FlowFindings,
    entities: Mapping[str, Entity],
    suffixes: CompanySuffixes,
    *,
    kyc: KycProfile | None = None,
    documents: DocumentFindings | None = None,
) -> PiiTable:
    """The table of one alert, built only from saved facts, so a restart gives the same one."""
    parties = {key: tuple(_names(entity, suffixes)) for key, entity in entities.items()}
    if kyc is not None and kyc.legal_name is not None:
        known = parties.get(kyc.customer_id, ())
        parties[kyc.customer_id] = (*known, *_company_names(kyc.legal_name.text, suffixes))
    readings = [doc.reading for doc in documents.documents if doc.reading] if documents else []
    confirmers = tuple(dict.fromkeys(reading.confirmed_by.value for reading in readings if reading.confirmed_by.value))
    known_owner: dict[str, str] = {}
    for entity_id, names in parties.items():
        for form in names:
            known_owner.setdefault(_company_key(form), entity_id)
    people: list[tuple[str, ...]] = []
    for name in confirmers:
        if suffixes.stem(name) is not None:
            key = _company_key(name)
            if (existing := known_owner.get(key)) is not None:
                if name not in parties[existing]:
                    parties[existing] = (*parties[existing], name)
            else:
                label = next(f"PARTY-{n}" for n in itertools.count(1) if f"PARTY-{n}" not in parties)
                forms = tuple(_company_names(name, suffixes))
                parties[label] = forms
                for form in forms:
                    known_owner.setdefault(_company_key(form), label)
        elif _is_person_name(name):
            people.append(tuple(_person_names(name)))
    return PiiTable(
        parties,
        customer_id=alert.customer_id,
        searched={key: normalize_name(entity.name.text) for key, entity in entities.items()},
        people=people,
        accounts=(
            *_ledger_accounts(alert, flow),
            *(item.value for reading in readings for item in reading.account_numbers),
        ),
    )


def _is_person_name(text: str) -> bool:
    """Whether a confirmer is a name and not a role, in any script. `María de la Cruz` is, `the supplier` isn't."""
    if "," in text:
        parts = [side.strip() for side in text.split(",")]
        if len(parts) != 2 or not all(parts):
            return False
        # Surname-first names have one main family-name word (optionally with particles) before the comma.
        surname_words = [word for word in parts[0].split() if not _PARTICLE.fullmatch(word)]
        if len(surname_words) != 1:
            return False
        text = f"{parts[0]} {parts[1]}"
    words = text.split()
    if any(word.casefold() in _NOT_A_NAME for word in words):
        return False
    if not all(
        char.isalpha() or unicodedata.category(char)[0] == "M" or char in ".'\u2019-" for char in "".join(words)
    ):
        return False
    # Not lower case, so also a letter of a script that has no capitals. `d'Angelo` and `al-Rashid` count too.
    named = [any(part[:1].isalpha() and not part[0].islower() for part in re.split("['\u2019-]", w)) for w in words]
    if len(words) == 1:
        return named[0] and words[0][0].isalpha() and not words[0][0].isupper()
    return any(named) and all(is_name or _PARTICLE.fullmatch(word) for word, is_name in zip(words, named, strict=True))


def _names(entity: Entity, suffixes: CompanySuffixes) -> Iterable[str]:
    name = entity.name.text
    if not isinstance(entity, Person):
        return _company_names(name, suffixes)
    return _person_names(name, titles=True)


def _person_names(name: str, *, titles: bool = False) -> Iterator[str]:
    """Keep the recorded spelling first. A comma explicitly places the family name first."""
    yield name
    family, comma, given = name.partition(",")
    if comma:
        family, given = family.strip(), given.strip()
        if not family or not given or "," in given:
            return
    else:
        parts = name.rsplit(maxsplit=1)
        if len(parts) < 2:
            return
        given, family = parts
    first = given.split()[0]
    for words in dict.fromkeys((given, first)):
        yield f"{words} {family}"
        yield f"{family}, {words}"
        yield f"{family},{words}"
        yield f"{family} {words}"
    if titles:
        yield f"{first[0]}. {family}"
        yield f"Miss {family}"
        for title in ("Mr", "Mrs", "Ms", "Dr"):
            yield f"{title} {family}"
            yield f"{title}. {family}"


def _company_key(name: str) -> str:
    """Fold case, accents, periods, commas and spacing so punctuation variants match the same company."""
    return " ".join(fold_text(name).replace(".", "").replace(",", " ").split())


def _company_names(name: str, suffixes: CompanySuffixes) -> Iterable[str]:
    """The name, and the name without its legal ending. A one-word stem could be part of another company's name."""
    stem = suffixes.stem(name)
    return (name, stem) if stem and len(stem.split()) > 1 else (name,)


def _ledger_accounts(alert: AlertDetail, flow: FlowFindings) -> Iterator[str]:
    yield alert.account_id
    if flow.credited_account:
        yield flow.credited_account
    for hop in flow.hops:
        yield from (hop.from_account, hop.to_account)
    if flow.funnel:
        yield flow.funnel.account_id
        yield from (credit.from_account for credit in flow.funnel.credits)
