"""The draft: one object per alert, posted to the review queue and written to submissions.json."""

from typing import Self

from pydantic import model_validator

from aml_agent.contracts.base import Contract, ModelOutput, NonEmpty
from aml_agent.contracts.codes import AdverseMedia, Disposition, ReasonCode, ScreeningResult


class Citation(Contract):
    claim: str
    source_id: str
    quote: str


class FollowUp(Contract):
    reason: ReasonCode
    question: str


class CaseProse(ModelOutput):
    """The writer supplies prose only. Each follow-up refers to an existing decision reason."""

    reasoning: NonEmpty
    innocent_explanation: NonEmpty
    assumptions: NonEmpty
    next_check: NonEmpty
    follow_ups: tuple[FollowUp, ...]


class Draft(Contract):
    """Exactly the object in docs/OUTPUT_CONTRACT.md: `alert_id`, then `FIELDS` of tools/evaluate.py.

    It enforces the second limit of ADR 0008: an escalation carries at least one reason code, and a closure
    carries none.
    """

    alert_id: str
    disposition: Disposition
    reasons: tuple[ReasonCode, ...]
    policy_ids: tuple[str, ...]
    flow_path: tuple[str, ...]
    beneficial_owners: tuple[str, ...]
    screening_result: ScreeningResult
    adverse_media: AdverseMedia
    citations: tuple[Citation, ...]
    follow_ups: tuple[FollowUp, ...]
    narrative: str

    @model_validator(mode="after")
    def _two_fixed_limits(self) -> Self:
        if self.disposition is Disposition.ESCALATE and not self.reasons:
            raise ValueError("An escalation needs at least one reason code (ADR 0008)")
        if self.disposition is Disposition.CLOSE and self.reasons:
            raise ValueError("A closure carries no reason code (ADR 0008)")
        return self
