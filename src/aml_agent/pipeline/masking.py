"""The model client that keeps the bank's personal data from the model platforms.

It goes inside `TracingModelClient`, so our own trace keeps the real names as evidence (POL-RECORDS-2026) while the
platforms and the recordings only get placeholders.
"""

import re
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

from pydantic import ValidationError

from aml_agent.contracts import (
    AlertDetail,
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
)
from aml_agent.guardrails.pii_table import PiiTable, UnknownPlaceholder
from aml_agent.policy.company_suffixes import CompanySuffixes
from aml_agent.ports import ModelClient

NO_BANK_DATA = frozenset({"article_facts", "article_second_read", "preflight"})
"""The prompts that get only public news and policy text. Every other prompt is masked, also one added later."""

SENT_UNMASKED: frozenset[str] = frozenset()
"""Prompts that send the bank's real text because placeholders made them misread it. Put one here to turn masking off
for it, and record the gap in docs/security-guardrails.md section 6.1."""

POLICY_LABELS = frozenset({"policies", "policy_reference"})
"""Policy text names no customer, and its quotes are checked word for word."""

_PERSON_NAME = re.compile(r"[A-Z][\w.'\u2019-]*(?:\s+[A-Z][\w.'\u2019-]*)+")

_table: ContextVar[PiiTable | None] = ContextVar("pii_table", default=None)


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
            return await self._model.complete(call)
        table = _table.get()
        if table is None:
            raise GuardrailViolation(f"no lookup table for {call.prompt.prompt_id}: the call was not sent")
        masker = table.masker()
        blocks = tuple(
            block
            if block.label in POLICY_LABELS
            else block.model_copy(
                update={"content": block.content.model_copy(update={"text": masker.mask(block.content.text)})}
            )
            for block in call.data
        )
        result = await self._model.complete(call.model_copy(update={"data": blocks}))
        try:
            answer = call.output_model.model_validate(masker.restore(result.parsed.model_dump(mode="json")))
        except (UnknownPlaceholder, ValidationError):
            # Neither error may carry case text into a message.
            raise ModelInvalidOutput(f"the answer to {call.prompt.prompt_id} could not be restored") from None
        return result.model_copy(update={"parsed": answer})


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
    confirmers = (reading.confirmed_by.value for reading in readings)
    return PiiTable(
        parties,
        people=[name for name in confirmers if name and _PERSON_NAME.fullmatch(name.strip())],
        accounts=(
            *_ledger_accounts(alert, flow),
            *(item.value for reading in readings for item in reading.account_numbers),
        ),
    )


def _names(entity: Entity, suffixes: CompanySuffixes) -> Iterable[str]:
    name = entity.name.text
    if not isinstance(entity, Person):
        return _company_names(name, suffixes)
    words = name.split()
    if len(words) < 2:
        return (name,)
    first, last = words[0], words[-1]
    titles = (f"{title}{dot} {last}" for title in ("Mr", "Mrs", "Ms", "Dr") for dot in ("", "."))
    return (name, f"{first} {last}", f"{last}, {first}", f"{first[0]}. {last}", f"Miss {last}", *titles)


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
