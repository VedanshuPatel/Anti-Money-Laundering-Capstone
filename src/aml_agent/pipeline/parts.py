"""The agents the pipeline is given, by the call it makes to each (docs/contracts.md section 3).

`app.py` binds each agent to its model, prompts and gateway and passes it in here. The pipeline calls the agents it
imports directly, and these through their shapes.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from aml_agent.contracts import (
    AlertDetail,
    CaseFacts,
    Decision,
    Draft,
    Entity,
    FlowFindings,
    OwnershipFindings,
    PartyRequest,
    PolicyReview,
    ReviewFailure,
    ReviewResult,
    UntrustedText,
)
from aml_agent.graph import CaseGraph
from aml_agent.policy import Parameters


class OwnershipAgent(Protocol):
    """Step 4a. It adds what it reads to the graph."""

    async def run(
        self, alert: AlertDetail, flow: FlowFindings, parameters: Parameters, graph: CaseGraph
    ) -> OwnershipFindings: ...

    def registry(self, requests: Sequence[PartyRequest], graph: CaseGraph) -> Mapping[str, Entity]:
        """The registry record of each party, from the graph alone, so a resumed alert reads nothing again."""
        ...


type PolicyReviewer = Callable[[CaseFacts, Decision, Sequence[UntrustedText]], Awaitable[PolicyReview]]
"""Step 6b. The last argument is the text of the two procedures in force."""

type CaseWriter = Callable[[CaseFacts, Decision, PolicyReview, Sequence[ReviewFailure]], Awaitable[Draft]]
"""Step 8. The last argument is what the reviewer refused, empty for the first draft."""

type DraftReviewer = Callable[[Draft, CaseFacts], Awaitable[ReviewResult]]

type CodeNote = Callable[[CaseFacts, Decision, PolicyReview], Draft]
"""The draft code writes when the writer's repairs are used up."""


@dataclass(frozen=True)
class Parts:
    ownership: OwnershipAgent
    policy_review: PolicyReviewer
    case_writer: CaseWriter
    reviewer: DraftReviewer
    code_note: CodeNote
