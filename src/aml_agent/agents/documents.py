"""Document and profile agent, plan sections 6.5 and 6.6."""

from datetime import date

from aml_agent.contracts import (
    AlertDetail,
    CallContext,
    ConfigInvalid,
    DocFacts,
    DocReading,
    DocumentFindings,
    ModelCallContext,
    ModelOutput,
    ModelUnavailable,
    NotFound,
    RecordInvalid,
    ServiceUnavailable,
    GuardrailViolation,
    ModelInvalidOutput,
    ModelTruncated,
    ModelRefused,
    Step,
    UntrustedText,
)
from aml_agent.guardrails.document_evidence import check_reading, contains_identifier
from aml_agent.ports import BankGateway, ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry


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
    for attempt in range(2):
        try:
            result = await model.complete(call)
        except ModelUnavailable:
            return None
        except (ModelInvalidOutput, ModelTruncated, ModelRefused):
            continue
        if not isinstance(result.parsed, expected):
            raise ConfigInvalid(f"Unexpected output for {prompt_id}")
        if isinstance(result.parsed, DocReading):
            reading = check_reading(result.parsed, data["document_text"].text)
            if (
                attempt == 0
                and account_present
                and not any(item.value == data["credited_account"].text for item in reading.account_numbers)
            ):
                continue
            if isinstance(reading, expected):
                return reading
        return result.parsed
    return None


async def run(
    alert: AlertDetail,
    *,
    bank: BankGateway,
    model: ModelClient,
    prompts: PromptRegistry,
    credited_account: str,
    payment_date: date,
    policy_reference: UntrustedText,
    previous: DocumentFindings | None = None,
    second_read_ids: tuple[str, ...] = (),
) -> DocumentFindings:
    """Read each source on the alert's manifest and return evidence-backed findings."""
    if second_read_ids and (previous is None or not set(second_read_ids).issubset(alert.documents)):
        raise GuardrailViolation("Second reads require prior findings and IDs from the manifest")
    if previous is not None and tuple(doc.doc_id for doc in previous.documents) != alert.documents:
        raise GuardrailViolation("Saved documents do not match the alert manifest")
    ctx = CallContext(alert_id=alert.alert_id, component="documents")
    step = Step.SECOND_READS if second_read_ids else Step.DOCUMENTS
    prompt_id = "document_second_read" if second_read_ids else "document_facts"
    context = ModelCallContext(alert_id=alert.alert_id, step=step, agent=ctx.component)
    documents = []
    found = []
    for doc_id in second_read_ids or alert.documents:
        try:
            document = await bank.get_document(ctx, alert.alert_id, doc_id)
        except (NotFound, RecordInvalid, ServiceUnavailable):
            documents.append(DocFacts(doc_id=doc_id, reading=None))
            continue
        if document.doc_id != doc_id or document.text.source_id != doc_id:
            raise GuardrailViolation("Document source does not match the manifest")
        if not document.text.text.strip():
            documents.append(DocFacts(doc_id=doc_id, reading=None))
            continue
        present = contains_identifier(document.text.text, credited_account)
        if present:
            found.append(doc_id)
        data = {
            "document_text": document.text,
            "credited_account": UntrustedText(text=credited_account, source_id=alert.alert_id),
            "payment_date": UntrustedText(text=payment_date.isoformat(), source_id=alert.alert_id),
            "policy_reference": policy_reference,
        }
        reading = await _read(model, prompts, prompt_id, data, context, DocReading, account_present=present)
        documents.append(DocFacts(doc_id=doc_id, reading=reading))
    return DocumentFindings(
        documents=tuple(documents), account_found_in=tuple(found), activity_judgment=None, disagreements=()
    )
