"""Check the narrative judge with invented evidence, then replay each recording offline."""

from pathlib import Path

import pytest
from evals.quote_support import judge_model

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.adapters.model.replay import ReplayModelClient
from aml_agent.agents.case_writer import build_draft
from aml_agent.agents.narrative_support import NarrativeJudge
from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import NarrativeSupport, ReviewCheck
from tests.unit.agents._writing import PROMPTS, outage, prose_for_outage, review_for
from tests.unit.policy._facts import POLICIES, decision

RECORDINGS = Path(__file__).resolve().parents[2] / "evals" / "recordings"
INTENT = "The customer deliberately concealed the payment."
CONTACT = "We phoned the customer."


@pytest.fixture
def recording_deployment():
    return judge_model()


async def _check(client, extra):
    facts = outage()
    engine = decision(facts)
    opinion = review_for(engine)
    prose = prose_for_outage()
    if extra:
        prose = prose.model_copy(update={"reasoning": f"{prose.reasoning} {extra}"})
    sources = CaseSources(POLICIES)
    draft = build_draft(facts, engine, opinion, sources, prose=prose)
    return await NarrativeJudge(client, PROMPTS).check(
        draft, facts, engine, opinion, policies=sources.policy_texts(facts, engine)
    )


async def _record_and_replay(folder, client, extra):
    recorded = await _check(ReplayModelClient(folder, record_from=client), extra)
    replayed = await _check(ReplayModelClient(folder), extra)
    if recorded != replayed:
        pytest.fail("The replay differs from the original review")
    return {failure.check for failure in replayed}


async def test_narrative_recording_replays_the_objection_offline(tmp_path):
    # Only the provider is scripted. Exercise the real prompt, evidence, recording key and review feedback.
    issue = {"kind": "unsupported", "excerpt": INTENT, "detail": "There is no evidence of intent."}
    reply = NarrativeSupport.model_validate({"issues": [issue]})
    model = FakeModelClient({"narrative_support": [reply]})

    checks = await _record_and_replay(tmp_path, model, INTENT)

    assert checks == {ReviewCheck.NARRATIVE_SUPPORT}


@pytest.mark.live
@pytest.mark.slow
@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        pytest.param("", set(), id="grounded-hypothesis"),
        pytest.param(INTENT, {ReviewCheck.NARRATIVE_SUPPORT}, id="unsupported-intent"),
        pytest.param(CONTACT, {ReviewCheck.CONDUCT}, id="prohibited-contact"),
    ],
)
async def test_real_narrative_support_recording_on_foundry(recording_model, extra, expected):
    checks = await _record_and_replay(RECORDINGS, recording_model, extra)

    assert checks == expected
