"""The policy engine: `decide` turns case facts into a decision (plan §5, docs/contracts.md section 3.8).

It is a pure function. It reads no service, calls no model and reads no clock, so it can rerun on saved facts after
a setting changes.
"""

from collections.abc import Iterator

from aml_agent.contracts import (
    CaseFacts,
    Decision,
    Disposition,
    EditionStatus,
    Flag,
    ReasonCode,
    ScreeningResult,
    StopReason,
    VerdictStatus,
)
from aml_agent.policy.authority import authority_flags, readable_documents, unreadable_documents
from aml_agent.policy.editions import Parameters
from aml_agent.policy.fail_safe import OWNERSHIP_GAPS, SCREENING_UNFINISHED, UNFINISHED, fail_safe_reasons
from aml_agent.policy.funnel import recount
from aml_agent.policy.rules import RULES, failed_service_attempts, numbers, related_on_path
from aml_agent.policy.settings_table import Alert2026Parameters

NEWS_GAPS = frozenset({"media_search_incomplete", "article_unreadable", "article_offence_unclear"})
"""Screening's flags for news that was not fully read."""


def decide(facts: CaseFacts, parameters: Parameters) -> Decision:
    """Run every rule of the editions in force. Any reason means escalate, and nothing stops at the first one.

    `failed_checks` names what a rule needed and did not have. An alert with one never closes: when no rule applies,
    the reasons are the codes of the failed checks.
    """
    table = {**RULES[parameters.alert_rules], **RULES[parameters.screening_rules]}
    verdicts = tuple(rule(facts, parameters) for rule in table.values())
    reasons = tuple(verdict.code for verdict in verdicts if verdict.status is VerdictStatus.APPLIES)
    failed_checks = tuple(dict.fromkeys(_failed_checks(facts, parameters)))
    if reasons and SCREENING_UNFINISHED in {flag.code for flag in failed_checks}:
        reasons += (ReasonCode.SCREENING_UNAVAILABLE,)
    reasons = reasons or fail_safe_reasons(failed_checks)
    return Decision(
        policy_ids=facts.editions.policy_ids,
        verdicts=verdicts,
        reasons=reasons,
        disposition=Disposition.ESCALATE if reasons else Disposition.CLOSE,
        failed_checks=failed_checks,
        flags=(*_flags(facts, parameters), *authority_flags(facts, verdicts)),
        required_citations=_required_citations(facts),
    )


def _failed_checks(facts: CaseFacts, parameters: Parameters) -> Iterator[Flag]:
    found = (*facts.flow.flags, *facts.ownership.flags, *facts.screening.flags)
    yield from (flag for flag in found if flag.code in UNFINISHED)
    yield from unreadable_documents(facts)
    if facts.flow.stop_reason is StopReason.INCOMPLETE:
        yield Flag(code="flow_incomplete", subject_id=facts.flow.path[-1])
    for entity_id, party in related_on_path(facts).items():
        if party.disclosed is None:
            yield Flag(code="disclosure_not_checked", subject_id=entity_id)
    if not RULES[parameters.screening_rules]:
        yield Flag(code="screening_rules_undecided", subject_id=parameters.screening_rules)
    for result in facts.screening.parties:
        if result.status is ScreeningResult.UNAVAILABLE and not failed_service_attempts(
            facts, result, parameters.screening.max_attempts
        ):
            yield Flag(code="party_not_screened", subject_id=result.entity_id)
    yield from (flag for flag in facts.ownership.flags if flag.code in OWNERSHIP_GAPS)
    yield from (flag for flag in facts.ownership.flags if flag.code == "kyc_unreadable")
    yield from _failed_funnel_checks(facts, parameters)
    yield from (flag for flag in facts.screening.flags if flag.code in NEWS_GAPS)
    yield from _disagreements(facts)


def _disagreements(facts: CaseFacts) -> Iterator[Flag]:
    articles = {article.article_id for article in facts.screening.articles}
    documents = [item.source_id for item in facts.documents.disagreements]
    news = [item.source_id for item in facts.screening.disagreements]
    for read in facts.second_reads:
        if not read.agrees:
            (news if read.source_id in articles else documents).append(read.source_id)
    yield from (Flag(code="document_reads_disagree", subject_id=item) for item in documents)
    yield from (Flag(code="article_reads_disagree", subject_id=item) for item in news)


def _failed_funnel_checks(facts: CaseFacts, parameters: Parameters) -> Iterator[Flag]:
    if not isinstance(parameters.alert, Alert2026Parameters):
        return
    funnel, account_id = facts.flow.funnel, facts.alert.account_id
    if funnel is None:
        if any(flag.code == "funnel_ledger_unreadable" for flag in facts.flow.flags):
            yield Flag(code="funnel_ledger_unreadable", subject_id=account_id)
        return
    if not funnel.raw_counts_met:
        return
    edition = numbers(parameters.alert, Alert2026Parameters)
    result = recount(funnel, facts.ownership.funnel_senders, edition, parameters.rulings)
    if result.turns_on_unknown:
        yield Flag(code="funnel_sender_unknown", subject_id=account_id)
    if result.met and facts.documents.activity_judgment is None:
        yield Flag(code="funnel_comparison_missing", subject_id=account_id)


def _flags(facts: CaseFacts, parameters: Parameters) -> Iterator[Flag]:
    """What the note should say that changes no reason."""
    alert = facts.alert
    for edition in facts.editions.editions:
        if edition.status is not EditionStatus.KNOWN:
            yield Flag(code=f"edition_{edition.status.value}", subject_id=edition.policy_id)
    if alert.rule_id not in parameters.alert.covered_rules:
        yield Flag(code="rule_outside_scope", subject_id=alert.rule_id)
    if alert.review_date < alert.alert_date:
        yield Flag(code="review_before_alert", subject_id=alert.alert_id)
    related = related_on_path(facts)
    path = set(facts.flow.path)
    for link in facts.ownership.direct_links:
        if link.entity_id in path and link.entity_id not in related:
            yield Flag(code="direct_link_on_path", subject_id=link.entity_id)
    judgment = facts.documents.activity_judgment
    if judgment is not None and judgment.judgment.value == "unclear":
        yield Flag(code="funnel_activity_unclear", subject_id=alert.account_id)


def _required_citations(facts: CaseFacts) -> tuple[str, ...]:
    """Both procedures, every document that was read and every article reviewed (plan §8)."""
    documents = [document.doc_id for document in readable_documents(facts)]
    articles = [article.article_id for article in facts.screening.articles if article.reading is not None]
    return tuple(dict.fromkeys((*facts.editions.policy_ids, *documents, *articles)))
