"""Build a review-ready draft from a fixed decision. The writer only supplies prose."""

from collections.abc import Sequence
from dataclasses import dataclass

from aml_agent.agents.case_note import KYC_REFRESH_PREFIX, kyc_refresh_policy, narrative, permitted, team
from aml_agent.agents.citations import citations
from aml_agent.agents.policy_review import CaseSources, findings, labelled
from aml_agent.agents.writer_fields import WRITER_FIELDS, only
from aml_agent.contracts import (
    CaseFacts,
    CaseProse,
    ConfigInvalid,
    Decision,
    Draft,
    FollowUp,
    ModelCallContext,
    ModelInvalidOutput,
    ModelRefused,
    ModelTruncated,
    ModelUnavailable,
    PolicyReview,
    ReasonCode,
    ReviewFailure,
    Step,
    View,
)
from aml_agent.guardrails.draft_text import TextEvidence
from aml_agent.guardrails.policy_evidence import review_for_note
from aml_agent.policy import is_fail_safe
from aml_agent.ports import ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry

_QUESTIONS = {
    ReasonCode.PAYEE_AUTHORITY: "verify who authorised the credited account for this payment on the payment date",
    ReasonCode.ROUND_TRIPPING: "identify the economic purpose for the funds returning through the traced holders",
    ReasonCode.UNDISCLOSED_RELATED_PARTY: "verify why the registry relationship is absent from the customer's KYC file",
    ReasonCode.FUNNEL_ACTIVITY: "reconcile the sender count and rapid outflows with the customer's expected activity",
    ReasonCode.SANCTIONS_EXPOSURE: "verify the matched parties and combined listed ownership of the flow-path entities",
    ReasonCode.LISTED_PARTY_INTEREST: "verify the listed person's directorship and effective interest",
    ReasonCode.ADVERSE_MEDIA: "verify the subject's identity and whether the reported charges remain unresolved",
    ReasonCode.SCREENING_UNAVAILABLE: "repeat the unavailable search and record the list version and result",
}


_UNFINISHED = {
    ReasonCode.PAYEE_AUTHORITY: "read the documents named above and verify whether they support this payment",
    ReasonCode.UNDISCLOSED_RELATED_PARTY: "read the KYC profile and verify which related parties it discloses",
    ReasonCode.FUNNEL_ACTIVITY: "compare the receipts with the customer's expected activity",
    ReasonCode.ADVERSE_MEDIA: "finish the news review named above",
    ReasonCode.SCREENING_UNAVAILABLE: "identify and screen every party that was not searched",
}
"""What to ask when the code names a check to finish."""


def _fallback(decision: Decision) -> CaseProse:
    unfinished = is_fail_safe(decision)
    questions = _UNFINISHED if unfinished else _QUESTIONS
    follow_ups = tuple(
        FollowUp(reason=code, question=f"Can {team(code)} {questions[code]}?") for code in decision.reasons
    )
    if unfinished:
        assessment = "The records establish no escalation reason, but a required check was not finished."
        next_check = f"{follow_ups[0].question} Reassess the recommendation when the check is finished."
    elif follow_ups:
        assessment = "The findings meet the escalation conditions above. An analyst should verify the evidence."
        next_check = (
            f"{follow_ups[0].question} Reassess the recommendation if verification removes the applicable grounds."
        )
    else:
        assessment = (
            "The recorded findings trigger no escalation rule. This assessment is limited to the available records."
        )
        next_check = (
            "The analyst should check payment support. Reassess if new evidence establishes an escalation reason."
        )
    return CaseProse(
        reasoning=assessment,
        innocent_explanation="An ordinary commercial payment is possible. The checks alone cannot establish intent.",
        assumptions=(
            "Code wrote this note, so the assumptions behind the recommendation were not assessed. "
            "The analyst should consider what it takes for granted."
        ),
        next_check=next_check,
        follow_ups=follow_ups,
    )


def _valid(prose: CaseProse, decision: Decision, *, refresh_active: bool) -> bool:
    sections = (
        prose.reasoning,
        prose.innocent_explanation,
        prose.assumptions,
        prose.next_check,
        *(q.question for q in prose.follow_ups),
    )
    if not refresh_active:
        text = " ".join(" ".join(sections).upper().split())
        if KYC_REFRESH_PREFIX in text or "KYC REFRESH" in text:
            return False
    if not all(permitted(s) for s in sections):
        return False
    if {item.reason for item in prose.follow_ups} != set(decision.reasons):
        return False
    for item in prose.follow_ups:
        question = item.question.strip()
        if len(question) < 15 or team(item.reason).casefold() not in question.casefold():
            return False
    return True


def _routed(item: FollowUp, refresh_policy: str) -> FollowUp:
    if item.reason != ReasonCode.UNDISCLOSED_RELATED_PARTY or "kyc refresh" in item.question.casefold():
        return item
    return FollowUp(reason=item.reason, question=item.question + f" Request a KYC refresh under {refresh_policy}.")


def build_draft(
    facts: CaseFacts, decision: Decision, review: PolicyReview, sources: CaseSources, *, prose: CaseProse | None = None
) -> Draft:
    """Also used without prose after writer failure or exhausted reviewer repairs."""
    policies = sources.policy_texts(facts, decision)
    checked = review_for_note(review, decision, policies)
    if checked.gaps or any(c.view == View.DISPUTE for c in checked.checks):
        evidence = TextEvidence(facts, decision, sources.passages(facts), sources.related_alert_ids(facts))
        checked = evidence.for_note(checked)
    refresh_policy = kyc_refresh_policy(policies)
    refresh_active = refresh_policy is not None
    if prose is None or not _valid(prose, decision, refresh_active=refresh_active):
        prose = _fallback(decision)
    return Draft(
        alert_id=facts.alert.alert_id,
        disposition=decision.disposition,
        reasons=decision.reasons,
        policy_ids=decision.policy_ids,
        flow_path=facts.flow.path,
        beneficial_owners=facts.ownership.beneficial_owners,
        screening_result=facts.screening.outcome,
        adverse_media=facts.screening.media_outcome,
        citations=citations(facts, decision, sources, policies),
        follow_ups=tuple(_routed(item, refresh_policy) for item in prose.follow_ups)
        if refresh_policy is not None
        else prose.follow_ups,
        narrative=narrative(
            facts,
            decision,
            checked,
            prose,
            policies=policies,
            refresh_active=refresh_active,
            refresh_policy=refresh_policy,
            related_alerts=sources.related_alert_ids(facts),
        ),
    )


def writing_evidence(
    facts: CaseFacts, decision: Decision, checked: PolicyReview, failures: Sequence[ReviewFailure] = ()
) -> dict[str, object]:
    """The evidence behind the note. Narrative review gets all of it, and the writer gets `WRITER_FIELDS` of it."""
    evidence = findings(facts)
    # The saved Hop calls this amount. Restore the ledger's unit for both readers.
    for hop in evidence["flow"]["hops"]:
        hop["amount_usd"] = hop.pop("amount")
    if failures:
        evidence["review_failures"] = [failure.model_dump(mode="json") for failure in failures]
    return {
        "findings": evidence,
        "decision": decision.model_dump(mode="json"),
        "policy_review": checked.model_dump(mode="json"),
        "follow_up_teams": {code: team(code) for code in decision.reasons},
    }


def writer_input(
    facts: CaseFacts, decision: Decision, checked: PolicyReview, failures: Sequence[ReviewFailure] = ()
) -> dict[str, object]:
    evidence = writing_evidence(facts, decision, checked, failures)
    return {**evidence, "findings": only(evidence["findings"], WRITER_FIELDS)}


@dataclass(frozen=True)
class CaseWriter:
    model: ModelClient
    prompts: PromptRegistry

    async def write(
        self,
        facts: CaseFacts,
        decision: Decision,
        review: PolicyReview,
        sources: CaseSources,
        failures: Sequence[ReviewFailure] = (),
    ) -> Draft:
        policies = sources.policy_texts(facts, decision)
        checked = review_for_note(review, decision, policies)
        if is_fail_safe(decision):
            # A model could write the code up as a finding. Code says what was not checked.
            return build_draft(facts, decision, checked, sources)
        definition = self.prompts.load("case_writer")
        if definition.output_model is not CaseProse:
            raise ConfigInvalid("Expected CaseProse")
        alert_id = facts.alert.alert_id
        call = assemble_call(
            definition,
            labelled(writer_input(facts, decision, checked, failures), alert_id),
            ModelCallContext(alert_id=alert_id, step=Step.DRAFT, agent="case_writer"),
        )
        for _ in range(2):
            try:
                prose = (await self.model.complete(call)).parsed
            except ModelUnavailable:
                break
            except (ModelInvalidOutput, ModelRefused, ModelTruncated):
                continue
            if not isinstance(prose, CaseProse):
                raise ConfigInvalid("Unexpected case writer output")
            if _valid(prose, decision, refresh_active=kyc_refresh_policy(policies) is not None):
                return build_draft(facts, decision, checked, sources, prose=prose)
        return build_draft(facts, decision, checked, sources)
