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
) -> Output | None:
    definition = prompts.load(prompt_id)
    if definition.output_model is not expected:
        raise ConfigInvalid(f"Unexpected output model for {prompt_id}")
    call = assemble_call(definition, data, context)
    for _ in range(2):
        try:
            result = await model.complete(call)
        except (ModelInvalidOutput, ModelTruncated, ModelRefused):
            continue
        if not isinstance(result.parsed, expected):
            raise ConfigInvalid(f"Unexpected output for {prompt_id}")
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
) -> DocumentFindings:
    """Read each source on the alert's manifest and return evidence-backed findings."""
    ctx = CallContext(alert_id=alert.alert_id, component="documents")
    context = ModelCallContext(alert_id=alert.alert_id, step=Step.DOCUMENTS, agent=ctx.component)
    documents = []
    found = []
    for doc_id in alert.documents:
        document = await bank.get_document(ctx, alert.alert_id, doc_id)
        present = contains_identifier(document.text.text, credited_account)
        if present:
            found.append(doc_id)
        data = {
            "document_text": document.text,
            "credited_account": UntrustedText(text=credited_account, source_id=alert.alert_id),
            "payment_date": UntrustedText(text=payment_date.isoformat(), source_id=alert.alert_id),
            "policy_reference": policy_reference,
        }
        raw = await _read(model, prompts, "document_facts", data, context, DocReading)
        reading = check_reading(raw, document.text.text) if raw else None
        if reading and present and not any(item.value == credited_account for item in reading.account_numbers):
            raw = await _read(model, prompts, "document_facts", data, context, DocReading)
            reading = check_reading(raw, document.text.text) if raw else None
        documents.append(DocFacts(doc_id=doc_id, reading=reading))
    return DocumentFindings(
        documents=tuple(documents), account_found_in=tuple(found), activity_judgment=None, disagreements=()
    )
