"""Factual paragraphs for both the model-assisted draft and its deterministic fallback."""

import re
from collections.abc import Iterator

from aml_agent.agents.screening_hits import company_conflict_notes
from aml_agent.contracts import (
    CaseFacts,
    CaseProse,
    Decision,
    Disagreement,
    IdentifierMatch,
    PolicyReview,
    ReasonCode,
    SecondRead,
    Verdict,
    VerdictStatus,
    View,
)
from aml_agent.policy.authority import readable_documents

_REPORT = re.compile(r"\b(?:s[\s.-]*a[\s.-]*rs?|suspicious[\s-]+(?:activity|transaction)[\s-]+reports?)\b", re.I)
_SANCTIONS = {ReasonCode.SANCTIONS_EXPOSURE, ReasonCode.LISTED_PARTY_INTEREST, ReasonCode.SCREENING_UNAVAILABLE}


def team(reason: ReasonCode) -> str:
    """OP-25 uses the §7 routing groups for both editions."""
    return "Sanctions Compliance" if reason in _SANCTIONS else "AML Investigations"


def permitted(text: str) -> bool:
    return bool(text.strip()) and not _REPORT.search(text)


def _inline(text: str) -> str:
    return " ".join(text.split()) if permitted(text) else "[detail withheld]"


def _opening(decision: Decision) -> str:
    if not decision.reasons:
        return "Recommend that the analyst close the alert because no escalation reason applies."
    routes = " and ".join(dict.fromkeys(map(team, decision.reasons)))
    extra = " and request a KYC refresh" if ReasonCode.UNDISCLOSED_RELATED_PARTY in decision.reasons else ""
    return f"Recommend that the analyst escalate the alert for {decision.reasons[0]}. Refer to {routes}{extra}."


def _disputes(decision: Decision, review: PolicyReview) -> Iterator[str]:
    verdicts = {v.code: v.status for v in decision.verdicts}
    for check in review.checks:
        if check.view == View.DISPUTE:
            yield (
                f'Policy dispute on {check.code}. "{check.quote}" '
                f"The reviewer states “{_inline(check.reason)}” The engine verdict stands ({verdicts[check.code]})."
            )
    for gap in review.gaps:
        answer = f"{gap.code} {verdicts[gap.code]}" if gap.code else decision.disposition
        yield f'Policy gap. "{gap.quote}" {_inline(gap.point)} Engine decision stands ({answer}).'


def _unresolved(facts: CaseFacts, names: dict[str, str]) -> Iterator[str]:
    for flag in facts.screening.flags:
        subject = flag.subject_id or "the candidate"
        if flag.code == "screening_company_list_identifiers_missing":
            yield (
                f"Unresolved candidate {names.get(subject, subject)}. The list lacks both registration number "
                "and jurisdiction. Can the analyst obtain either identifier to verify this candidate?"
            )
        elif flag.code == "screening_person_name_differs":
            yield f"{subject} matched on birth date and nationality but the name fell below the threshold."
        elif flag.code == "screening_unresolved":
            yield f"Unresolved candidate {subject}. Can the analyst verify the missing identifiers?"
    yield from company_conflict_notes(facts.screening)


def _timeline(facts: CaseFacts, decision: Decision) -> Iterator[str]:
    alert, flow = facts.alert, facts.flow
    yield (
        f"Alert {alert.alert_id} dates from {alert.alert_date}. "
        f"The review on {alert.review_date} applies {', '.join(decision.policy_ids)}."
    )
    path = " → ".join(flow.path) or "unknown holders"
    yield f"Funds followed the path {path}. The recorded stop reason was {flow.stop_reason.value.replace('_', ' ')}."
    for hop in flow.hops:
        yield (
            f"On {hop.date}, {hop.tx_id} moved USD {hop.amount} "
            f"from {hop.from_account} to {hop.to_account} ({hop.holder_id})."
        )
    owners = facts.ownership.beneficial_owners
    yield (
        f"The final holder's identified beneficial owners were {', '.join(owners)}."
        if owners
        else ("No beneficial owners were identified for the final holder.")
    )
    for holder, interests in facts.ownership.owners_by_entity.items():
        for owner in interests:
            yield f"{owner.owner_id} holds {owner.pct}% effective ownership of {holder}."
    for related in facts.ownership.related:
        basis = ", ".join(related.basis)
        disclosure = {True: "disclosed", False: "undisclosed", None: "unknown"}[related.disclosed]
        yield f"{related.entity_id} is related through {basis}. KYC disclosure is {disclosure}."
    for difference in facts.ownership.kyc_differences:
        yield f"Registry and KYC differ for {difference.subject_id} ({difference.relation}, {difference.kind})."


def _searches(facts: CaseFacts, names: dict[str, str]) -> Iterator[str]:
    screening = facts.screening
    yield f"The screening outcome was {screening.outcome}. The adverse media outcome was {screening.media_outcome}."
    for party in screening.parties:
        name = names.get(party.entity_id, party.entity_id)
        who = party.entity_id if name == party.entity_id else f"{name} ({party.entity_id})"
        attempts = ", ".join(
            f"{a.at.date()} {_inline(a.name_key)} #{a.n} ({a.http_status or 'no response'})" for a in party.attempts
        )
        yield (
            f"The result for {who} was {party.status} on list {party.list_version or 'unknown'}. "
            f"Recorded attempts were {attempts or 'unavailable'}."
        )
        for hit in party.hits:
            differences = [key.value for key, status in hit.identifiers.items() if status == IdentifierMatch.DIFFER]
            if differences:
                yield f"Entry {hit.entry_id} differs on {', '.join(differences)}."
    for article in screening.articles:
        reading = article.reading
        basis = ", ".join(article.matched_identifiers) or "none"
        detail = "reading was unavailable"
        if reading:
            detail = (
                f"matching identifiers were {basis}. The reported role was {reading.subject_role.value or 'unstated'}. "
                f"The reported allegation was {_inline(reading.allegation.value or 'unstated')} "
                f"({reading.status.value or 'status unstated'})"
            )
        yield (
            f"Article {article.article_id} ({article.published or 'date unknown'}) for {article.subject_id} "
            f"was {article.relevance}. The {detail}."
        )


def _reason(verdict: Verdict) -> str:
    """Describe the engine inputs without redoing the rule or selecting another outcome."""
    data = verdict.inputs
    match verdict.code:
        case ReasonCode.SCREENING_UNAVAILABLE:
            return f"Screening for {data['parties']} remained unavailable after {data['attempts']} attempts."
        case ReasonCode.PAYEE_AUTHORITY:
            return (
                f"The file does not establish authority to credit {data['credited_account']} "
                f"on {data['payment_date']} for {data['invoices'] or 'the reported invoice'}."
            )
        case ReasonCode.ROUND_TRIPPING:
            return f"The funds reached {data['last_holder']}, the {str(data['ends_with']).replace('_', ' ')}."
        case ReasonCode.UNDISCLOSED_RELATED_PARTY:
            return f"The KYC file omits the relationship with {data['undisclosed']}."
        case ReasonCode.FUNNEL_ACTIVITY:
            return (
                f"Between {data['first_credit']} and {data['last_credit']}, {data['individuals']} people sent "
                f"{data['credits']} credits totalling USD {data['total']}. The outflow was {data['outflow_pct']}%. "
                f"The activity comparison was {data['activity']}."
            )
        case ReasonCode.SANCTIONS_EXPOSURE:
            if data["listed_entities"]:
                return f"Screening confirmed a match for {data['listed_entities']} on the flow path."
            return f"Listed owners jointly hold {data['combined_pct']}% of {data['held_entity']}."
        case ReasonCode.LISTED_PARTY_INTEREST:
            return (
                f"Listed owners include {data['listed_owners'] or 'none identified'}. "
                f"Listed directors include {data['listed_directors'] or 'none identified'}."
            )
        case ReasonCode.ADVERSE_MEDIA:
            return f"The news review found relevant coverage among {data['articles_reviewed']} articles."


def _basis(facts: CaseFacts, decision: Decision) -> Iterator[str]:
    for doc in readable_documents(facts):
        if doc.reading:
            record = doc.reading
            detail = record.result.value or record.stated_purpose.value or "no stated result"
            yield f"Document {doc.doc_id} ({record.kind.value or 'type unstated'}) reports {detail}."
    for verdict in decision.verdicts:
        if verdict.inputs.get("authority_conflict"):
            support, oppose = verdict.inputs["supporting_records"], verdict.inputs["opposing_records"]
            latest = verdict.inputs.get("deciding_record") or "none established"
            yield (
                f"Authority records conflict. {support} supported payment and {oppose} opposed it. "
                f"The deciding record was {latest}."
            )
        if verdict.code in decision.reasons and verdict.status == VerdictStatus.APPLIES:
            # A saved verdict may predate the current engine's input keys.
            try:
                detail = _reason(verdict)
            except KeyError:
                detail = "Verify the supporting findings against the saved rule inputs."
            yield f"{verdict.code} applies under {verdict.rule_id}. {detail}"


def _limits(facts: CaseFacts, decision: Decision) -> Iterator[str]:
    alert = facts.alert
    flags = (
        *facts.flow.flags,
        *facts.ownership.flags,
        *facts.screening.flags,
        *decision.flags,
        *decision.failed_checks,
    )
    limits = dict.fromkeys(f"{flag.code.replace('_', ' ')} ({flag.subject_id or alert.alert_id})" for flag in flags)
    if limits:
        yield "The file flags " + ", ".join(limits) + "."
    conflicts: tuple[Disagreement | SecondRead, ...] = (
        *facts.screening.disagreements,
        *facts.documents.disagreements,
        *[r for r in facts.second_reads if not r.agrees],
    )
    for conflict in conflicts:
        yield f"Readings of {conflict.source_id} differ on {', '.join(conflict.fields)}."


def narrative(facts: CaseFacts, decision: Decision, review: PolicyReview, prose: CaseProse) -> str:
    names = {p.entity_id: _inline(p.name.text) for p in facts.ownership.party_requests}
    rows = [
        _opening(decision),
        *_disputes(decision, review),
        *_unresolved(facts, names),
        *_timeline(facts, decision),
        *_searches(facts, names),
        *_basis(facts, decision),
        *_limits(facts, decision),
        "Assessment. " + _inline(prose.reasoning),
        "Innocent explanation. " + _inline(prose.innocent_explanation),
        "Next check. " + _inline(prose.next_check),
    ]
    return "\n".join(line if permitted(line) else "[detail withheld]" for line in rows)
