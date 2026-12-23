"""What an alert carries when it can't be finished (OP-36). Code writes it from the steps that were saved."""

from collections.abc import Mapping

from pydantic import JsonValue

from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import (
    AdverseMedia,
    AlertSummary,
    CaseFacts,
    Disposition,
    DocFacts,
    DocumentFindings,
    Draft,
    Flag,
    FlowFindings,
    FollowUp,
    KycProfile,
    OwnershipFindings,
    Policy,
    ReasonCode,
    ScreeningFindings,
    ScreeningResult,
    Step,
    StopReason,
)
from aml_agent.pipeline.saved import SavedDocuments, SavedEditions, SavedScreening, SecondReads
from aml_agent.policy import with_unseen_parties


def unfinished_case(
    editions: SavedEditions, saved: Mapping[Step, JsonValue], kyc: KycProfile | None, why: str
) -> tuple[CaseFacts, CaseSources]:
    """The facts so far and their sources. A step that never ended is marked as a check that failed."""
    alert = editions.alert
    flow = (
        FlowFindings.model_validate(saved[Step.FLOW])
        if Step.FLOW in saved
        else FlowFindings(
            path=(alert.customer_id,),
            hops=(),
            stop_reason=StopReason.INCOMPLETE,
            credited_account=None,
            payment_date=None,
            funnel=None,
        )
    )
    documents = SavedDocuments.model_validate(saved[Step.DOCUMENTS]) if Step.DOCUMENTS in saved else None
    screening = SavedScreening.model_validate(saved[Step.SCREENING]) if Step.SCREENING in saved else None
    facts = CaseFacts(
        alert=alert,
        editions=editions.result,
        flow=flow.model_copy(update={"flags": (Flag(code=why, subject_id=alert.alert_id), *flow.flags)}),
        ownership=(
            OwnershipFindings.model_validate(saved[Step.OWNERSHIP])
            if Step.OWNERSHIP in saved
            else _no_ownership(alert.customer_id)
        ),
        screening=screening.findings if screening else _no_screening(alert.customer_id),
        documents=_documents(alert.documents, documents, saved),
    )
    if Step.SECOND_READS in saved:
        second = SecondReads.model_validate(saved[Step.SECOND_READS])
        facts = facts.model_copy(
            update={"documents": second.documents, "screening": second.screening, "second_reads": second.reads}
        )
    sources = CaseSources(
        policies=tuple(Policy(policy_id=text.source_id, text=text) for text in editions.texts),
        documents=documents.originals if documents else (),
        articles=screening.originals if screening else (),
        kyc=kyc,
    )
    return with_unseen_parties(facts), sources


def _documents(
    manifest: tuple[str, ...], read: SavedDocuments | None, saved: Mapping[Step, JsonValue]
) -> DocumentFindings:
    if Step.FUNNEL_ACTIVITY in saved:
        return DocumentFindings.model_validate(saved[Step.FUNNEL_ACTIVITY])
    if read is not None:
        return read.findings
    unread = tuple(DocFacts(doc_id=doc_id, reading=None) for doc_id in manifest)
    return DocumentFindings(documents=unread, account_found_in=(), activity_judgment=None, disagreements=())


def _no_ownership(customer_id: str) -> OwnershipFindings:
    return OwnershipFindings(
        owners_by_entity={},
        beneficial_owners=(),
        related=(),
        direct_links=(),
        party_requests=(),
        kyc_differences=(),
        as_of_dates=(),
        expected_activity=None,
        funnel_senders=(),
        flags=(Flag(code="ownership_unfinished", subject_id=customer_id),),
    )


def _no_screening(customer_id: str) -> ScreeningFindings:
    return ScreeningFindings(
        parties=(),
        outcome=ScreeningResult.UNAVAILABLE,
        listed_ownership_by_entity={},
        articles=(),
        media_outcome=AdverseMedia.NONE,
        flags=(Flag(code="screening_unfinished", subject_id=customer_id),),
    )


def bare_draft(row: AlertSummary, why: str) -> Draft:
    """The entry of an alert whose record or saved findings can't be used. It holds only what the queue row says."""
    ended = "the time for the run ended" if why == "deadline_reached" else "it failed twice"
    return Draft(
        alert_id=row.alert_id,
        disposition=Disposition.ESCALATE,
        reasons=(ReasonCode.SCREENING_UNAVAILABLE,),
        policy_ids=(),
        flow_path=(row.customer_id,),
        beneficial_owners=(),
        screening_result=ScreeningResult.UNAVAILABLE,
        adverse_media=AdverseMedia.NONE,
        citations=(),
        follow_ups=(
            FollowUp(
                reason=ReasonCode.SCREENING_UNAVAILABLE,
                question=f"Can Sanctions Compliance investigate and screen alert {row.alert_id} by hand?",
            ),
        ),
        narrative=(
            f"Not checked: the investigation of {row.alert_id} was not finished because {ended}. "
            "Recommend that the analyst escalate the alert and investigate it from the start.\n"
            "No finding could be saved. The payment was not traced, no document was read and no party was screened. "
            "The reason given (screening_unavailable) names a check to finish. It is not a finding."
        ),
    )
