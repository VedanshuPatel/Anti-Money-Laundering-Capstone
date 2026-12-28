"""What a decision carries when a check failed and no rule applies (plan §8, ADR 0008).

An alert with a failed check can't close, and an escalation needs a reason code. Each failed check has the code of the
rule it left unanswered. The code then names the check to finish, and is not a finding.
"""

from collections.abc import Iterable, Mapping
from typing import Final

from aml_agent.contracts import CaseFacts, Decision, Flag, ReasonCode, ScreeningResult, StopReason, VerdictStatus

OWNERSHIP_GAPS: Final = frozenset({"entity_unreadable", "relationships_unreadable", "owner_share_missing"})
"""Ownership's flags for a missing record or share, so an owner, a director or a related party may be unseen."""

SCREENING_UNFINISHED: Final = "screening_unfinished"
UNFINISHED: Final = frozenset({"alert_failed", "deadline_reached", "ownership_unfinished", SCREENING_UNFINISHED})
"""Flags the pipeline puts in the findings of an alert it had to give up (OP-36). The first two say why."""

FAIL_SAFE_CODES: Final[Mapping[str, ReasonCode]] = {
    # OP-03
    "funnel_comparison_missing": ReasonCode.FUNNEL_ACTIVITY,
    "funnel_ledger_unreadable": ReasonCode.FUNNEL_ACTIVITY,
    "funnel_sender_unknown": ReasonCode.FUNNEL_ACTIVITY,
    # OP-26
    "media_search_incomplete": ReasonCode.ADVERSE_MEDIA,
    "article_unreadable": ReasonCode.ADVERSE_MEDIA,
    # OP-63
    "article_offence_unclear": ReasonCode.ADVERSE_MEDIA,
    # OP-27
    "document_unreadable": ReasonCode.PAYEE_AUTHORITY,
    "kyc_unreadable": ReasonCode.UNDISCLOSED_RELATED_PARTY,
    "disclosure_not_checked": ReasonCode.UNDISCLOSED_RELATED_PARTY,
    # OP-28: someone who may be listed was not searched
    "party_not_screened": ReasonCode.SCREENING_UNAVAILABLE,
    "flow_incomplete": ReasonCode.SCREENING_UNAVAILABLE,
    "screening_rules_undecided": ReasonCode.SCREENING_UNAVAILABLE,
    **dict.fromkeys(OWNERSHIP_GAPS, ReasonCode.SCREENING_UNAVAILABLE),
    # OP-29
    "document_reads_disagree": ReasonCode.PAYEE_AUTHORITY,
    "article_reads_disagree": ReasonCode.ADVERSE_MEDIA,
    # OP-36
    "ownership_unfinished": ReasonCode.SCREENING_UNAVAILABLE,
    SCREENING_UNFINISHED: ReasonCode.SCREENING_UNAVAILABLE,
    "alert_failed": ReasonCode.PAYEE_AUTHORITY,
    "deadline_reached": ReasonCode.PAYEE_AUTHORITY,
}
"""The code of each failed check. Every failed check the engine lists is here."""


def fail_safe_reasons(failed_checks: Iterable[Flag]) -> tuple[ReasonCode, ...]:
    """The codes of these failed checks, in the contract's order."""
    failed = {flag.code for flag in failed_checks}
    if failed & {"funnel_comparison_missing", "funnel_sender_unknown"}:
        # The unread profile is why the funnel test has no answer, so one code is enough (OP-27).
        failed.discard("kyc_unreadable")
    if len(failed) > 1:
        # Why the work stopped has a code only when every other check was finished.
        failed -= {"alert_failed", "deadline_reached"}
    codes = {FAIL_SAFE_CODES[code] for code in failed}
    return tuple(code for code in ReasonCode if code in codes)


def is_fail_safe(decision: Decision) -> bool:
    """Whether the decision escalates only because a check failed. Its codes are then no findings."""
    return bool(decision.reasons) and not any(verdict.status is VerdictStatus.APPLIES for verdict in decision.verdicts)


def with_unseen_parties(facts: CaseFacts) -> CaseFacts:
    """Report screening as unavailable when a gap in the ledger or the registry may hide a party (OP-28)."""
    hidden = facts.flow.stop_reason is StopReason.INCOMPLETE or any(
        flag.code in OWNERSHIP_GAPS for flag in facts.ownership.flags
    )
    if not hidden:
        return facts
    screening = facts.screening.model_copy(update={"outcome": ScreeningResult.UNAVAILABLE})
    return facts.model_copy(update={"screening": screening})
