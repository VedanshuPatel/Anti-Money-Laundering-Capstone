"""Record and replay the two BP-09 calls on one invented screening outage."""

from pathlib import Path

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.adapters.model.replay import ReplayModelClient
from aml_agent.agents.policy_review import CaseSources, PolicyReviewer
from tests.unit.agents._writing import PROMPTS, outage, prose_for_outage, review_for
from tests.unit.policy._facts import POLICIES, decision

RECORDINGS = Path(__file__).resolve().parents[2] / "evals" / "recordings"


async def _draft(model):
    from aml_agent.agents.case_writer import CaseWriter

    facts = outage()
    answer = decision(facts)
    sources = CaseSources(POLICIES)
    review = await PolicyReviewer(model, PROMPTS).review(facts, answer, sources)
    return await CaseWriter(model, PROMPTS).write(facts, answer, review, sources)


async def test_writing_prompts_replay_the_same_draft_offline(tmp_path):
    # Keep both agents and the recording adapter real. No live provider or committed fake recording.
    model = FakeModelClient({"policy_review": [review_for(decision(outage()))], "case_writer": [prose_for_outage()]})
    recorded = await _draft(ReplayModelClient(tmp_path, record_from=model))

    replayed = await _draft(ReplayModelClient(tmp_path))

    assert replayed == recorded


async def test_committed_writing_recordings_replay_the_screening_outage():
    # The current prompts, schemas and inputs must resolve both committed recording keys.
    replay = ReplayModelClient(RECORDINGS)

    draft = await _draft(replay)

    assert (draft.disposition, draft.reasons, draft.follow_ups[0].reason) == (
        "escalate",
        ("screening_unavailable",),
        "screening_unavailable",
    )


async def test_recorded_assessment_uses_plain_language_for_the_escalation_reason():
    replay = ReplayModelClient(RECORDINGS)

    draft = await _draft(replay)
    assessment = next(line for line in draft.narrative.splitlines() if line.startswith("Assessment. "))

    assert all(reason not in assessment for reason in draft.reasons)


@pytest.mark.live
@pytest.mark.slow
async def test_record_writing_prompts_on_foundry(recording_model):
    recorded = await _draft(ReplayModelClient(RECORDINGS, record_from=recording_model))

    replayed = await _draft(ReplayModelClient(RECORDINGS))

    assert replayed == recorded
