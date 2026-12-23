"""The edition check, the facts the engine decides on, its decision, the policy review and the reviewer's result."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Literal, Self

from pydantic import StrictInt, model_validator

from aml_agent.contracts.base import Contract, Flag, JsonScalar, ModelOutput, Source
from aml_agent.contracts.codes import Disposition, ReasonCode
from aml_agent.contracts.documents import DocumentFindings
from aml_agent.contracts.flow import FlowFindings
from aml_agent.contracts.ownership import OwnershipFindings
from aml_agent.contracts.records import AlertDetail
from aml_agent.contracts.screening import ScreeningFindings


# ---------- edition check (plan §5) ----------
class PolicyFamily(StrEnum):
    ALERT = "alert"
    SCREENING = "screening"


class EditionStatus(StrEnum):
    KNOWN = "known"
    NEW = "new"
    CHANGED = "changed"


class Edition(Contract):
    policy_id: str
    family: PolicyFamily
    status: EditionStatus
    text_fingerprint: str


class EditionResult(Contract):
    """The two procedures in force on the review date, and whether the rule code was written for each."""

    policy_ids: tuple[str, ...]
    editions: tuple[Edition, ...]


# ---------- case facts ----------
class SecondRead(Contract):
    """A second, skeptical read of a deciding source at step 7. `fields` names where it differs from the first."""

    source_id: str
    agrees: bool
    fields: tuple[str, ...]


class CaseFacts(Contract):
    """Everything the policy engine decides on. `decide` can rerun on saved facts."""

    alert: AlertDetail
    editions: EditionResult
    flow: FlowFindings
    ownership: OwnershipFindings
    screening: ScreeningFindings
    documents: DocumentFindings
    second_reads: tuple[SecondRead, ...] = ()


# ---------- policy engine ----------
class VerdictStatus(StrEnum):
    APPLIES = "applies"
    DOES_NOT_APPLY = "does_not_apply"


class Verdict(Contract):
    """One rule function's answer for one reason code under one edition, with what it read and why."""

    code: ReasonCode
    rule_id: str
    status: VerdictStatus
    inputs: Mapping[str, JsonScalar]
    evidence: tuple[Source, ...]


class Decision(Contract):
    """The engine's answer. Code decides: no model output becomes a reason or a disposition."""

    policy_ids: tuple[str, ...]
    verdicts: tuple[Verdict, ...]
    reasons: tuple[ReasonCode, ...]
    disposition: Disposition
    failed_checks: tuple[Flag, ...]
    flags: tuple[Flag, ...]
    required_citations: tuple[str, ...]


# ---------- policy review (model) ----------
class View(StrEnum):
    AGREE = "agree"
    DISPUTE = "dispute"


class PolicyCheck(Contract):
    """The review agent's view of one verdict. `code` names the verdict checked; it adds no reason."""

    code: ReasonCode
    view: View
    reason: str
    quote: str


class PolicyGap(Contract):
    """A point where the policy text doesn't settle the case. `code` is None when no reason code is concerned."""

    code: ReasonCode | None
    point: str
    quote: str


class PolicyReview(ModelOutput):
    """What the policy review call returns. It changes the note and nothing else: the engine's answer stands."""

    checks: tuple[PolicyCheck, ...]
    gaps: tuple[PolicyGap, ...]


# ---------- reviewer ----------
class QuoteCheck(Contract):
    """The model's assessment of one indexed claim against its own quote."""

    index: StrictInt
    verdict: Literal["supported", "contradicted", "insufficient"]


class QuoteSupport(ModelOutput):
    """Evidence checks in citation order. The reviewer owns the draft-level result."""

    checks: tuple[QuoteCheck, ...]


class NarrativeIssue(Contract):
    """A specific passage that needs repair in the note or a follow-up question."""

    kind: Literal["unsupported", "contradicted", "prohibited"]
    excerpt: str
    detail: str


class NarrativeSupport(ModelOutput):
    """Only objections to the candidate text. The engine owns the decision."""

    issues: tuple[NarrativeIssue, ...]


class ReviewCheck(StrEnum):
    """The plan §8 checks and the separate review of narrative claims and conduct."""

    CONTRACT = "contract"
    QUOTES = "quotes"
    REASONS = "reasons"
    FOLLOW_UPS = "follow_ups"
    FACTS = "facts"
    QUOTE_SUPPORT = "quote_support"
    NARRATIVE_SUPPORT = "narrative_support"
    CONDUCT = "conduct"


class ReviewFailure(Contract):
    check: ReviewCheck
    field: str
    detail: str


class ReviewResult(Contract):
    """The reviewer's verdict on a draft. `passed` is true exactly when there are no failures."""

    passed: bool
    failures: tuple[ReviewFailure, ...]

    @model_validator(mode="after")
    def _passed_means_no_failures(self) -> Self:
        if self.passed == bool(self.failures):
            raise ValueError("passed must be true exactly when there are no failures")
        return self
