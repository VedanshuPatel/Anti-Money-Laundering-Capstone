"""Factual paragraphs for both the model-assisted draft and its deterministic fallback."""

import re
from collections.abc import Iterator, Mapping
from datetime import date
from fractions import Fraction

from aml_agent.agents.media import unmatched_age, unresolved_lead
from aml_agent.agents.screening_hits import company_conflict_notes
from aml_agent.contracts import (
    AuthorityResult,
    CaseFacts,
    CaseProse,
    Decision,
    DifferenceKind,
    Disagreement,
    DocKind,
    DocReading,
    IdentifierMatch,
    PolicyReview,
    ReasonCode,
    SecondRead,
    SourceSystem,
    StatedPurpose,
    Verdict,
    VerdictStatus,
    View,
)
from aml_agent.guardrails.document_evidence import named_role
from aml_agent.guardrails.policy_evidence import NOT_REVIEWED
from aml_agent.policy import is_fail_safe
from aml_agent.policy.authority import bank_initiated_callback, readable_documents

KYC_REFRESH = "POL-KYC-REFRESH-2026"
_REPORT = re.compile(
    r"\b(?:s[\s.-]*a[\s.-]*rs?(?!\.l\b)|suspicious[\s-]+(?:activity|transaction)[\s-]+reports?)\b", re.I
)
_ROLE_PROHIBITION = re.compile(r"\bNo investigator may file a Suspicious Activity Report\b", re.I)
_SANCTIONS = {ReasonCode.SANCTIONS_EXPOSURE, ReasonCode.LISTED_PARTY_INTEREST, ReasonCode.SCREENING_UNAVAILABLE}


def team(reason: ReasonCode) -> str:
    """OP-25 uses the §7 routing groups for both editions."""
    return "Sanctions Compliance" if reason in _SANCTIONS else "AML Investigations"


def permitted(text: str) -> bool:
    return bool(text.strip()) and not _REPORT.search(text)


def _inline(text: str) -> str:
    return " ".join(text.split()) if permitted(text) else "[detail withheld]"


_GAPS = {
    "alert_failed": "the investigation of {0} was not finished because it failed twice",
    "deadline_reached": "the investigation of {0} was not finished because the time for the run ended",
    "ownership_unfinished": "the owners and directors were not looked up",
    "screening_unfinished": "the sanctions and news searches were not finished",
    "document_unreadable": "document {0} could not be read",
    "kyc_unreadable": "the KYC profile of {0} could not be read",
    "disclosure_not_checked": "whether the KYC profile discloses {0} could not be checked",
    "flow_incomplete": "the payment could not be followed past {0}",
    "party_not_screened": "{0} could not be screened",
    "entity_unreadable": "the registry record of {0} could not be read",
    "relationships_unreadable": "the registry links of {0} could not be read",
    "owner_share_missing": "an ownership share in {0} is missing",
    "funnel_ledger_unreadable": "the receipts of {0} could not be read",
    "funnel_sender_unknown": "whether every sender to {0} counts could not be checked",
    "funnel_comparison_missing": "the receipts of {0} could not be compared with the customer's expected activity",
    "media_search_incomplete": "the news search did not finish for {0}",
    "article_unreadable": "article {0} could not be read",
}


def _gaps(facts: CaseFacts, decision: Decision) -> Iterator[str]:
    """What could not be checked, one phrase for each failed check."""
    fields = {item.source_id: item.fields for item in (*facts.documents.disagreements, *facts.screening.disagreements)}
    fields |= {read.source_id: read.fields for read in facts.second_reads if not read.agrees}
    for flag in decision.failed_checks:
        subject = flag.subject_id or facts.alert.alert_id
        if flag.code.endswith("_reads_disagree"):
            on = ", ".join(field.replace("_", " ") for field in fields.get(subject, ()))
            yield f"two readings of {subject} did not agree" + (f" on {on}" if on else "")
        else:
            yield _GAPS.get(flag.code, "a required check of {0} was not finished").format(subject)


def _opening(facts: CaseFacts, decision: Decision, refresh_active: bool) -> str:
    gaps = "; ".join(dict.fromkeys(_gaps(facts, decision)))
    return (f"Not fully checked: {gaps}. " if gaps else "") + _recommendation(decision, refresh_active)


def _recommendation(decision: Decision, refresh_active: bool) -> str:
    if not decision.reasons:
        return "Recommend that the analyst close the alert because no escalation reason applies."
    routes = " and ".join(dict.fromkeys(map(team, decision.reasons)))
    refresh = refresh_active and ReasonCode.UNDISCLOSED_RELATED_PARTY in decision.reasons
    route = f"Refer to {routes}{' and request a KYC refresh' if refresh else ''}."
    if is_fail_safe(decision):
        codes = ", ".join(decision.reasons)
        return (
            "Recommend that the analyst escalate the alert because a required check was not finished. "
            f"The reason given ({codes}) names the check to finish. It is not a finding. {route}"
        )
    return f"Recommend that the analyst escalate the alert for {decision.reasons[0]}. {route}"


def _policy_excerpt(quote: str, policies: Mapping[str, str]) -> str:
    """Only checked policy text can quote the restriction on investigators. Keep any redaction local."""
    matches = ", ".join(key for key, text in policies.items() if quote in text)
    excerpt = quote if not _REPORT.search(_ROLE_PROHIBITION.sub("", quote)) else "[detail withheld]"
    return f"{matches} reads “{excerpt}”"


def _disputes(decision: Decision, review: PolicyReview, policies: Mapping[str, str]) -> Iterator[str]:
    verdicts = {v.code: v.status for v in decision.verdicts}
    for check in review.checks:
        if check.view == View.DISPUTE:
            yield (
                f"Policy dispute on {check.code}. {_policy_excerpt(check.quote, policies)} "
                f"The reviewer states “{_inline(check.reason)}” The engine verdict stands ({verdicts[check.code]})."
            )
    for gap in review.gaps:
        answer = f"{gap.code} {verdicts[gap.code]}" if gap.code else decision.disposition
        excerpt = _policy_excerpt(gap.quote, policies)
        yield f"Policy gap. {excerpt} {_inline(gap.point)} Engine decision stands ({answer})."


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


def _number(value: object, *, usd: bool = False) -> str:
    """Round only for display. Saved verdicts carry exact ratios as strings."""
    amount = format(Fraction(str(value)), ".2f")
    return amount if usd else amount.rstrip("0").rstrip(".")


def related_alert_line(facts: CaseFacts, related_alerts: tuple[str, ...]) -> str:
    """The queue cross-reference is for the analyst only (B-09)."""
    return f"Other queued alerts for {facts.alert.customer_id} include {', '.join(related_alerts)}."


def _timeline(facts: CaseFacts, decision: Decision, related_alerts: tuple[str, ...]) -> Iterator[str]:
    alert, flow = facts.alert, facts.flow
    yield (
        f"Alert {alert.alert_id} dates from {alert.alert_date}. "
        f"The review on {alert.review_date} applies {', '.join(decision.policy_ids)}."
    )
    if related_alerts:
        yield related_alert_line(facts, related_alerts)
    path = " → ".join(flow.path) or "unknown holders"
    yield f"Funds followed the path {path}. The recorded stop reason was {flow.stop_reason.value.replace('_', ' ')}."
    for hop in flow.hops:
        yield (
            f"On {hop.date}, {hop.tx_id} moved USD {_number(hop.amount, usd=True)} "
            f"from {hop.from_account} to {hop.to_account} ({hop.holder_id})."
        )
        if hop.other_candidates:
            yield f"Other qualifying transfers considered with {hop.tx_id} included {', '.join(hop.other_candidates)}."
    owners = facts.ownership.beneficial_owners
    yield (
        f"The final holder's identified beneficial owners were {', '.join(owners)}."
        if owners
        else ("No beneficial owners were identified for the final holder.")
    )
    for holder, interests in facts.ownership.owners_by_entity.items():
        for owner in interests:
            yield f"{owner.owner_id} holds {_number(owner.pct)}% effective ownership of {holder}."
    for related in facts.ownership.related:
        basis = ", ".join(related.basis)
        disclosure = {True: "disclosed", False: "undisclosed", None: "unknown"}[related.disclosed]
        yield f"{related.entity_id} is related through {basis}. KYC disclosure is {disclosure}."


def _kyc(facts: CaseFacts, decision: Decision, refresh_active: bool) -> Iterator[str]:
    ownership = facts.ownership
    registry: list[str] = []
    for source in ownership.as_of_dates:
        if source.system == SourceSystem.REGISTRY:
            registry.append(source.record_id)
        if source.as_of is not None:
            label = "KYC" if source.system == SourceSystem.KYC else source.system
            yield f"The {label} record {source.record_id} was current as of {source.as_of}."
    for difference in ownership.kyc_differences:
        subject = f"{difference.subject_id} ({difference.relation})"
        if difference.kind == DifferenceKind.PCT_DIFFERS:
            registry_pct, kyc_pct = difference.registry_pct, difference.kyc_pct
            if registry_pct is None or kyc_pct is None:
                yield f"The registry and KYC disagree on the ownership percentage for {subject}."
            else:
                share = _number(registry_pct)
                yield f"For {subject}, the registry records {share}% and KYC records {_number(kyc_pct)}%."
        elif difference.kind == DifferenceKind.REGISTRY_ONLY:
            yield f"The registry lists {subject} but KYC omits it."
        else:
            yield f"KYC lists {subject} but the registry omits it."
    undisclosed = ReasonCode.UNDISCLOSED_RELATED_PARTY in decision.reasons and not is_fail_safe(decision)
    if refresh_active and (ownership.kyc_differences or undisclosed):
        registry.extend(
            edge.record_id
            for party in ownership.related
            if party.disclosed is False
            for edge in party.source_edges
            if edge.system == SourceSystem.REGISTRY
        )
        evidence = ", ".join(dict.fromkeys(registry)) or "source ID unavailable"
        yield (
            f"Recommend a KYC refresh for {facts.alert.customer_id} under {KYC_REFRESH} "
            f"to reconcile the discrepancy with the registry ({evidence})."
        )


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
    missing_birth_dates = {flag.subject_id for flag in screening.flags if flag.code == "media_birth_date_missing"}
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
        if unmatched_age(article) and article.subject_id in missing_birth_dates:
            yield "The registry has no birth date to check the reported age."
        elif article.age_match is False and article.expected_age is not None:
            yield "The reported age differs from the age expected on the publication date."
        elif unresolved_lead(article):
            yield "This is an unresolved lead. The article gives too few details to establish identity."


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
                f"{data['credits']} credits totalling USD {_number(data['total'], usd=True)}. "
                f"The outflow was {_number(data['outflow_pct'])}%. "
                f"The activity comparison was {data['activity']}."
            )
        case ReasonCode.SANCTIONS_EXPOSURE:
            if data["listed_entities"]:
                return f"Screening confirmed a match for {data['listed_entities']} on the flow path."
            return f"Listed owners jointly hold {_number(data['combined_pct'])}% of {data['held_entity']}."
        case ReasonCode.LISTED_PARTY_INTEREST:
            return (
                f"Listed owners include {data['listed_owners'] or 'none identified'}. "
                f"Listed directors include {data['listed_directors'] or 'none identified'}."
            )
        case ReasonCode.ADVERSE_MEDIA:
            count = data["articles_reviewed"]
            return f"The news review found relevant coverage among {count} {'article' if count == 1 else 'articles'}."


def _coverage(record: DocReading, paid: date | None) -> Iterator[str]:
    made, start, end = record.made_on.value, record.valid_from.value, record.valid_until.value
    if made:
        yield f"The record dates from {made}."
    if start:
        yield f"The stated validity begins on {start}."
    if end:
        yield f"The stated validity ends on {end}."
    if record.unclear_validity.value:
        yield "The validity wording is unclear."
    elif record.result.value == AuthorityResult.CONFIRMED:
        if paid and end and end < paid:
            yield f"The confirmation expired before payment on {paid}."
        elif paid and (effective := start or made) and effective > paid:
            yield f"The confirmation was not yet valid on the payment date of {paid}."
        elif not end and record.kind.value == DocKind.CALLBACK_RECORD:
            yield "The callback has no stated expiry date."


def _document(record: DocReading, paid: date | None, *, edition_2026: bool) -> Iterator[str]:
    maker, provider = named_role(record.made_by), named_role(record.supplied_by)
    if maker and provider:
        yield f"The record was made by the {maker} and supplied by the {provider}."
    elif maker:
        yield f"The {maker} made the record."
    elif provider:
        yield f"The record was supplied by the {provider}."
    if record.invoice_numbers:
        yield f"It lists {', '.join(i.value for i in record.invoice_numbers)}."
    if record.account_numbers:
        yield f"It names {', '.join(a.value for a in record.account_numbers)} as payment account details."
    if record.stated_purpose.value == StatedPurpose.SUPPLIER_INVOICE:
        yield "The stated purpose is payment of a supplier invoice."
    elif record.stated_purpose.value == StatedPurpose.OTHER:
        yield "The document gives a reason for the payment."
    if result := record.result.value:
        yield f"The recorded outcome was classified as {result.replace('_', ' ')}."
    if record.kind.value == DocKind.CALLBACK_RECORD:
        contact = record.contact_source.value
        yield f"The callback used {contact.replace('_', ' ')}." if contact else "The contact source is unstated."
        if not bank_initiated_callback(record, edition_2026=edition_2026):
            yield "This record does not establish an independent bank callback."
        if record.result.value == AuthorityResult.CONFIRMED:
            if record.confirmed_by.value and (role := named_role(record.confirmed_by_role)):
                yield f"The record attributes confirmation to the {role}."
            elif record.confirmed_by.value:
                yield "Verify the confirming party's role."
            else:
                yield "The record does not identify both the person confirming and their role."
    if record.kind.value == DocKind.SUPPLIER_LETTER and edition_2026:
        yield "A supplier letter alone does not establish an independent bank callback."
    if record.kind.value in (DocKind.CALLBACK_RECORD, DocKind.SUPPLIER_LETTER):
        yield from _coverage(record, paid)


def _basis(facts: CaseFacts, decision: Decision) -> Iterator[str]:
    for doc in readable_documents(facts):
        if doc.reading:
            record = doc.reading
            kind = (record.kind.value or "type unstated").replace("_", " ")
            body = _document(record, facts.flow.payment_date, edition_2026="POL-ALERT-2026" in decision.policy_ids)
            yield " ".join((f"Document {doc.doc_id} is classified as {kind}.", *body))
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
    doc_ids = {*alert.documents, *(d.source_id for d in facts.documents.disagreements)}
    news_ids = {a.article_id for a in facts.screening.articles}
    news_ids.update(d.source_id for d in facts.screening.disagreements)
    conflicts: tuple[Disagreement | SecondRead, ...] = (
        *facts.documents.disagreements,
        *facts.screening.disagreements,
        *(r for r in facts.second_reads if not r.agrees),
    )
    for source, fields in dict.fromkeys((c.source_id, c.fields) for c in conflicts):
        line = f"Readings of {source} differ on {', '.join(fields)}."
        if source in doc_ids:
            line += f" Check whether this affects {ReasonCode.PAYEE_AUTHORITY}."
        elif source in news_ids:
            line += f" Check whether this affects {ReasonCode.ADVERSE_MEDIA}."
        yield line


def narrative(
    facts: CaseFacts,
    decision: Decision,
    review: PolicyReview,
    prose: CaseProse,
    *,
    policies: Mapping[str, str],
    refresh_active: bool,
    related_alerts: tuple[str, ...],
) -> str:
    names = {p.entity_id: _inline(p.name.text) for p in facts.ownership.party_requests}
    rows = [
        *_unresolved(facts, names),
        *_timeline(facts, decision, related_alerts),
        *_kyc(facts, decision, refresh_active),
        *_searches(facts, names),
        *_basis(facts, decision),
        *_limits(facts, decision),
        "Assessment. " + _inline(prose.reasoning),
        "Innocent explanation. " + _inline(prose.innocent_explanation),
        "Next check. " + _inline(prose.next_check),
    ]
    opening = _opening(facts, decision, refresh_active)
    body = (line if permitted(line) else "[detail withheld]" for line in rows)
    if review == NOT_REVIEWED:
        opening += "\nThe second check against the policy text was not completed. The engine's decision stands."
    return "\n".join((opening, *_disputes(decision, review, policies), *body))
