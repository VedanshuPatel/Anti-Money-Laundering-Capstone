"""Document and profile agent, plan sections 6.5 and 6.6."""

import operator
from collections.abc import Callable
from datetime import date
from typing import Any

from aml_agent.agents._names import normalize_person_name, person_names_match
from aml_agent.contracts import (
    ActivityJudgment,
    AlertDetail,
    AuthorityResult,
    CallContext,
    ConfigInvalid,
    Contract,
    Disagreement,
    DocFacts,
    DocKind,
    DocReading,
    Document,
    DocumentFindings,
    GuardrailViolation,
    ModelCallContext,
    ModelInvalidOutput,
    ModelOutput,
    ModelRefused,
    ModelTruncated,
    ModelUnavailable,
    NotFound,
    RecordInvalid,
    ServiceUnavailable,
    Source,
    SourceSystem,
    Stated,
    Step,
    UntrustedText,
)
from aml_agent.contracts.documents import account_key
from aml_agent.guardrails.document_evidence import check_reading, contains_account, has_quote
from aml_agent.ports import BankGateway, Clock, ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry


class FunnelComparison(Contract):
    """Stage 2 counts and eligibility from BP-06 plus the expected activity from Ownership."""

    credit_count: int
    sender_count: int
    counts_met: bool
    outflow_met: bool
    expected_activity: UntrustedText | None


async def _read[Output: ModelOutput](
    model: ModelClient,
    prompts: PromptRegistry,
    prompt_id: str,
    data: dict[str, UntrustedText],
    context: ModelCallContext,
    expected: type[Output],
    account_present: bool = False,
) -> Output | None:
    definition = prompts.load(prompt_id)
    if definition.output_model is not expected:
        raise ConfigInvalid(f"Unexpected output model for {prompt_id}")
    call = assemble_call(definition, data, context)
    # Keep verified facts from the first reading and fill only missing fields from a retry.
    answer: ModelOutput | None = None
    first_raw: DocReading | None = None
    account = data["credited_account"].text if account_present else ""
    for attempt in range(2):
        try:
            result = await model.complete(call)
        except ModelUnavailable:
            break
        except (ModelInvalidOutput, ModelTruncated, ModelRefused):
            continue
        if not isinstance(result.parsed, DocReading):
            answer = result.parsed
            break
        checked = check_reading(result.parsed, data["document_text"].text)
        if isinstance(answer, DocReading):
            assert first_raw is not None
            answer = _fill_missing(answer, checked, first_raw=first_raw, retry_raw=result.parsed)
        else:
            first_raw = result.parsed
            answer = checked
        missed_account = account_present and not answer.names_account(account)
        if attempt == 0 and (missed_account or _missing_values(result.parsed, checked)):
            continue
        break
    if answer is not None and not isinstance(answer, expected):
        raise ConfigInvalid(f"Unexpected output for {prompt_id}")
    return answer


_APPROVAL_FIELDS = (
    "kind",
    "made_by",
    "supplied_by",
    "contact_source",
    "result",
    "confirmed_by",
    "confirmed_by_role",
    "made_on",
    "valid_from",
    "valid_until",
    "signed",
    "supplier_letterhead",
    "unclear_validity",
)


def _values_conflict(name: str, left: object, right: object) -> bool:
    if left is None or right is None:
        return False
    if name == "confirmed_by" and isinstance(left, str) and isinstance(right, str):
        return not person_names_match(left, right, operator.eq)
    return left != right


def _fill_missing(
    first: DocReading,
    retry: DocReading,
    *,
    first_raw: DocReading,
    retry_raw: DocReading,
) -> DocReading:
    """Keep verified facts from the first reading and fill only missing fields from the retry.

    Never keep `confirmed` when the two original readings contradict each other on any fact approval depends on,
    or when a rejected boundary date from the first reading is not recovered by the retry.
    """
    updates: dict[str, Any] = {}
    for name in DocReading.model_fields:
        left, right = getattr(first, name), getattr(retry, name)
        if name == "invoice_accounts":
            seen_links = {(link.invoice_number, link.account_number) for link in left}
            extra_links = tuple(link for link in right if (link.invoice_number, link.account_number) not in seen_links)
            if extra_links:
                updates[name] = (*left, *extra_links)
        elif isinstance(left, tuple):
            seen = {account_key(item.value) if name == "account_numbers" else item.value for item in left}
            extra = tuple(
                item
                for item in right
                if (account_key(item.value) if name == "account_numbers" else item.value) not in seen
            )
            if extra:
                updates[name] = (*left, *extra)
        elif (left.value is None and right.value is not None) or (
            name == "result" and left.value == AuthorityResult.CONFIRMED and right.value != AuthorityResult.CONFIRMED
        ):
            updates[name] = right
    contradiction = any(
        _values_conflict(name, getattr(first_raw, name).value, getattr(retry_raw, name).value)
        for name in _APPROVAL_FIELDS
    )
    rejected_boundaries = {
        name
        for name in ("valid_from", "valid_until")
        if getattr(first_raw, name).value is not None and getattr(first, name).value is None
    }
    unrecovered_boundary = bool(rejected_boundaries) and not (rejected_boundaries <= updates.keys())
    merged_result = updates.get("result", first.result)
    if (contradiction or unrecovered_boundary) and merged_result.value == AuthorityResult.CONFIRMED:
        updates["result"] = Stated[AuthorityResult](value=None, quote=None)
    if (
        rejected_boundaries
        and first_raw.unclear_validity.value is None
        and first.unclear_validity.value is not None
        and retry.unclear_validity.value is None
        and rejected_boundaries <= updates.keys()
    ):
        updates["unclear_validity"] = retry.unclear_validity
    return first.model_copy(update=updates) if updates else first


_OTHER_COMPARE_FIELDS = (
    "kind",
    "made_by",
    "supplied_by",
    "invoice_numbers",
    "account_numbers",
    "invoice_accounts",
    "stated_purpose",
)


def _values(reading: DocReading, name: str) -> set[object]:
    """Compare claims independently of the length or formatting of the supporting quote."""
    if name == "invoice_accounts":
        if reading.invoice_accounts:
            return {(p.invoice_number, account_key(p.account_number)) for p in reading.invoice_accounts}
        invoices = {item.value for item in reading.invoice_numbers}
        accounts = {account_key(item.value) for item in reading.account_numbers}
        if len(invoices) == 1 and len(accounts) == 1:
            return {(next(iter(invoices)), next(iter(accounts)))}
        return set()
    fact = getattr(reading, name)
    if isinstance(fact, tuple):
        return {item.value for item in fact}
    if fact.value is None:
        return set()
    if name == "confirmed_by" and isinstance(fact.value, str):
        return {normalize_person_name(fact.value)}
    return {fact.value}


def _missing_values(first: DocReading, second: DocReading) -> set[str]:
    return {name for name in DocReading.model_fields if _values(first, name) - _values(second, name)}


def _field_differs(first: DocReading, second: DocReading, name: str) -> bool:
    if name == "confirmed_by":
        left, right = first.confirmed_by.value, second.confirmed_by.value
        if left is not None and right is not None:
            return not person_names_match(left, right, operator.eq)
        return left != right
    return _values(first, name) != _values(second, name)


def _differences(first: DocReading | None, second: DocReading | None) -> tuple[str, ...]:
    if first is None or second is None:
        return ("reading",)
    fields = (
        _OTHER_COMPARE_FIELDS
        if first.kind.value == DocKind.OTHER and second.kind.value == DocKind.OTHER
        else tuple(DocReading.model_fields)
    )
    return tuple(name for name in fields if _field_differs(first, second, name))


async def _compare_activity(
    alert_id: str,
    comparison: FunnelComparison,
    model: ModelClient,
    prompts: PromptRegistry,
) -> ActivityJudgment | None:
    if (
        not comparison.counts_met
        or not comparison.outflow_met
        or comparison.expected_activity is None
        or not comparison.expected_activity.text.strip()
    ):
        return None
    activity_data = {
        "expected_activity": comparison.expected_activity,
        "credit_count": UntrustedText(text=str(comparison.credit_count), source_id=alert_id),
        "sender_count": UntrustedText(text=str(comparison.sender_count), source_id=alert_id),
    }
    activity_ctx = ModelCallContext(alert_id=alert_id, step=Step.FUNNEL_ACTIVITY, agent="documents")
    judgment = await _read(model, prompts, "funnel_activity", activity_data, activity_ctx, ActivityJudgment)
    if judgment is not None and not has_quote(judgment.quote, comparison.expected_activity.text):
        judgment = None
    return judgment


async def run(
    alert: AlertDetail,
    *,
    bank: BankGateway,
    model: ModelClient,
    prompts: PromptRegistry,
    credited_account: str,
    payment_date: date,
    policy_reference: UntrustedText,
    clock: Clock | None = None,
    previous: DocumentFindings | None = None,
    second_read_ids: tuple[str, ...] = (),
    comparison: FunnelComparison | None = None,
    on_document: Callable[[Document], None] | None = None,
    on_second_read: Callable[[DocFacts], None] | None = None,
) -> DocumentFindings:
    """Read the manifest at step 4b. Pass the saved findings for later steps.

    At 5b supply the eligible counts and expected activity in comparison.
    At 7 supply only the deciding source IDs for independent review.
    """
    if second_read_ids and (previous is None or not set(second_read_ids).issubset(alert.documents)):
        raise GuardrailViolation("Second reads require prior findings and IDs from the manifest")
    if previous is not None and tuple(doc.doc_id for doc in previous.documents) != alert.documents:
        raise GuardrailViolation("Saved documents do not match the alert manifest")
    if comparison is not None:
        if previous is None or second_read_ids:
            raise GuardrailViolation("Funnel comparison requires its own step after document reading")
        judgment = await _compare_activity(alert.alert_id, comparison, model, prompts)
        return previous.model_copy(update={"activity_judgment": judgment})
    if previous is not None and not second_read_ids:
        return previous
    ctx = CallContext(alert_id=alert.alert_id, component="documents")
    step = Step.SECOND_READS if second_read_ids else Step.DOCUMENTS
    prompt_id = "document_second_read" if second_read_ids else "document_facts"
    context = ModelCallContext(alert_id=alert.alert_id, step=step, agent=ctx.component)
    documents = []
    found = []
    selected = tuple(dict.fromkeys(second_read_ids)) if second_read_ids else alert.documents
    for doc_id in selected:
        try:
            document = await bank.get_document(ctx, alert.alert_id, doc_id)
        except (NotFound, RecordInvalid, ServiceUnavailable):
            documents.append(DocFacts(doc_id=doc_id, reading=None))
            continue
        if document.doc_id != doc_id or document.text.source_id != doc_id:
            raise GuardrailViolation("Document source does not match the manifest")
        if on_document is not None and previous is None:
            on_document(document)
        if not document.text.text.strip():
            documents.append(DocFacts(doc_id=doc_id, reading=None))
            continue
        source = (
            Source(system=SourceSystem.DOCUMENT, record_id=doc_id, as_of=None, retrieved_at=clock.now())
            if clock is not None
            else None
        )
        present = contains_account(document.text.text, credited_account)
        if present:
            found.append(doc_id)
        data = {
            "document_text": document.text,
            "credited_account": UntrustedText(text=credited_account, source_id=alert.alert_id),
            "payment_date": UntrustedText(text=payment_date.isoformat(), source_id=alert.alert_id),
            "policy_reference": policy_reference,
        }
        reading = await _read(model, prompts, prompt_id, data, context, DocReading, account_present=present)
        documents.append(DocFacts(doc_id=doc_id, reading=reading, source=source))
    if previous is not None:
        originals = {doc.doc_id: doc.reading for doc in previous.documents}
        changes = {item.source_id: item for item in previous.disagreements}
        for doc in documents:
            if on_second_read is not None:
                on_second_read(doc)
            fields = _differences(originals[doc.doc_id], doc.reading)
            if fields:
                changes[doc.doc_id] = Disagreement(source_id=doc.doc_id, fields=fields)
        return previous.model_copy(update={"disagreements": tuple(changes.values())})
    return DocumentFindings(
        documents=tuple(documents), account_found_in=tuple(found), activity_judgment=None, disagreements=()
    )
