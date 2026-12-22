"""The agents the pipeline is given, by the call it makes to each (docs/contracts.md section 3).

`app.py` binds each agent to its model, prompts and gateway and passes it in here. The pipeline calls the agents it
imports directly, and these through their shapes.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import (
    CaseFacts,
    Decision,
    Draft,
    PolicyReview,
    ReviewFailure,
    ReviewResult,
)

type PolicyReviewer = Callable[[CaseFacts, Decision, CaseSources], Awaitable[PolicyReview]]
"""Step 6b receives the sources saved for this alert, including all effective policy families."""

type CaseWriter = Callable[[CaseFacts, Decision, PolicyReview, CaseSources, Sequence[ReviewFailure]], Awaitable[Draft]]
"""Step 8. The last argument is what the reviewer refused, empty for the first draft."""

type DraftReviewer = Callable[[Draft, CaseFacts], Awaitable[ReviewResult]]

type CodeNote = Callable[[CaseFacts, Decision, PolicyReview, CaseSources], Draft]
"""The draft code writes when the writer's repairs are used up."""


@dataclass(frozen=True)
class Parts:
    policy_review: PolicyReviewer
    case_writer: CaseWriter
    reviewer: DraftReviewer
    code_note: CodeNote
