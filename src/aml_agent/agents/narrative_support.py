"""Ground the final analyst note and follow-up questions in the evidence supplied to the writer."""

from collections.abc import Mapping
from dataclasses import dataclass

from aml_agent.agents.case_note import related_alert_line
from aml_agent.agents.case_writer import writing_evidence
from aml_agent.agents.policy_review import labelled
from aml_agent.contracts import (
    CaseFacts,
    ConfigInvalid,
    Decision,
    Draft,
    ModelCallContext,
    ModelInvalidOutput,
    ModelRefused,
    ModelTruncated,
    NarrativeSupport,
    PolicyReview,
    ReviewCheck,
    ReviewFailure,
    Step,
)
from aml_agent.ports import ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry


def _failures(draft: Draft, answer: NarrativeSupport) -> tuple[ReviewFailure, ...]:
    fields = {"narrative": draft.narrative}
    fields.update({f"follow_ups[{i}].question": item.question for i, item in enumerate(draft.follow_ups)})
    failures = []
    for issue in answer.issues:
        excerpt, detail = issue.excerpt.strip(), issue.detail.strip()
        if not excerpt or not detail:
            raise ModelInvalidOutput("A narrative objection requires an excerpt and explanation")
        matched = [field for field, text in fields.items() if excerpt in text]
        if not matched:
            raise ModelInvalidOutput("Narrative objection does not identify a passage in this draft")
        check = ReviewCheck.CONDUCT if issue.kind == "prohibited" else ReviewCheck.NARRATIVE_SUPPORT
        for field in matched:
            failures.append(ReviewFailure(check=check, field=field, detail=f'{issue.kind}: "{excerpt}" {detail}'))
    return tuple(failures)


@dataclass(frozen=True)
class NarrativeJudge:
    model: ModelClient
    prompts: PromptRegistry

    async def check(
        self,
        draft: Draft,
        facts: CaseFacts,
        decision: Decision,
        opinion: PolicyReview,
        *,
        policies: Mapping[str, str],
        related_alerts: tuple[str, ...] = (),
    ) -> tuple[ReviewFailure, ...]:
        definition = self.prompts.load("narrative_support")
        if definition.output_model is not NarrativeSupport:
            raise ConfigInvalid("Expected NarrativeSupport")
        data = writing_evidence(facts, decision, opinion)
        data["policies"] = dict(policies)
        # The note includes the date of each attempt. The writer's replayable findings omit the clocks.
        data["screening_dates"] = {
            party.entity_id: [a.at.date().isoformat() for a in party.attempts] for party in facts.screening.parties
        }
        note = draft.narrative
        if related_alerts:
            local = related_alert_line(facts, related_alerts)
            note = "\n".join(line for line in note.splitlines() if line != local)
        data["narrative"] = note
        data["follow_ups"] = [q.model_dump(mode="json") for q in draft.follow_ups]
        call = assemble_call(
            definition,
            labelled(data, facts.alert.alert_id),
            ModelCallContext(alert_id=facts.alert.alert_id, step=Step.DRAFT, agent="narrative_support"),
        )

        async def read() -> tuple[ReviewFailure, ...]:
            answer = (await self.model.complete(call)).parsed
            if not isinstance(answer, NarrativeSupport):
                raise ConfigInvalid("Unexpected narrative support output")
            return _failures(draft, answer)

        try:
            return await read()
        except (ModelInvalidOutput, ModelRefused, ModelTruncated):
            return await read()
