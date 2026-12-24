"""Check the narrative judge directly against invented evidence."""

import pytest
from evals.quote_support import judge_model

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.agents.case_writer import build_draft
from aml_agent.agents.narrative_support import NarrativeJudge
from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import NarrativeSupport, ReviewCheck
from tests.unit.agents._writing import PROMPTS, outage, prose_for_outage, review_for
from tests.unit.policy._facts import POLICIES, decision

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
    failures = await NarrativeJudge(client, PROMPTS).check(
        draft, facts, engine, opinion, policies=sources.policy_texts(facts, engine)
    )
    return {failure.check for failure in failures}


async def test_narrative_judge_reports_the_objection_offline():
    issue = {"kind": "unsupported", "excerpt": INTENT, "detail": "There is no evidence of intent."}
    reply = NarrativeSupport.model_validate({"issues": [issue]})
    model = FakeModelClient({"narrative_support": [reply]})

    checks = await _check(model, INTENT)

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
async def test_real_narrative_support_on_foundry(recording_model, extra, expected):
    checks = await _check(recording_model, extra)

    assert checks == expected
