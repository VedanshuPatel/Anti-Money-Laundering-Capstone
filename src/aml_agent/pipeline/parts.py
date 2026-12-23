"""Default writing and review agents, replaceable at the pipeline boundary (contracts §3)."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from aml_agent.agents import case_writer, policy_review
from aml_agent.agents.narrative_support import NarrativeJudge
from aml_agent.agents.policy_review import CaseSources
from aml_agent.agents.quote_support import QuoteJudge
from aml_agent.agents.reviewer import Reviewer
from aml_agent.contracts import (
    CaseFacts,
    Decision,
    Draft,
    PolicyReview,
    ReviewFailure,
    ReviewResult,
)
from aml_agent.policy import Parameters
from aml_agent.ports import ModelClient
from aml_agent.prompts.registry import PromptRegistry

type PolicyReviewer = Callable[[CaseFacts, Decision, CaseSources], Awaitable[PolicyReview]]
"""Step 6b receives the sources saved for this alert, including all effective policy families."""

type CaseWriter = Callable[[CaseFacts, Decision, PolicyReview, CaseSources, Sequence[ReviewFailure]], Awaitable[Draft]]
"""Step 8. The last argument is what the reviewer refused, empty for the first draft."""

type DraftReviewer = Callable[[Draft, CaseFacts, CaseSources, Parameters, PolicyReview], Awaitable[ReviewResult]]

type CodeNote = Callable[[CaseFacts, Decision, PolicyReview, CaseSources], Draft]
"""The draft code writes when the writer's repairs are used up."""


@dataclass(frozen=True)
class Parts:
    policy_review: PolicyReviewer
    case_writer: CaseWriter
    start_review: Callable[[], DraftReviewer]
    code_note: CodeNote

    @classmethod
    def from_agents(cls, model: ModelClient, prompts: PromptRegistry) -> "Parts":
        return cls(
            policy_review=policy_review.PolicyReviewer(model, prompts).review,
            case_writer=case_writer.CaseWriter(model, prompts).write,
            start_review=lambda: Reviewer(QuoteJudge(model, prompts), NarrativeJudge(model, prompts)).review,
            code_note=case_writer.build_draft,
        )
