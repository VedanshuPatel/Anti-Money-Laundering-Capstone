"""Check the two BP-09 writing calls on one invented screening outage."""

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.agents.policy_review import CaseSources, PolicyReviewer
from tests.unit.agents._writing import PROMPTS, outage, prose_for_outage, review_for
from tests.unit.policy._facts import POLICIES, decision


async def _draft(model):
    from aml_agent.agents.case_writer import CaseWriter

    facts = outage()
    answer = decision(facts)
    sources = CaseSources(POLICIES)
    review = await PolicyReviewer(model, PROMPTS).review(facts, answer, sources)
    return await CaseWriter(model, PROMPTS).write(facts, answer, review, sources)


async def test_writing_prompts_draft_the_screening_outage_offline():
    model = FakeModelClient({"policy_review": [review_for(decision(outage()))], "case_writer": [prose_for_outage()]})

    draft = await _draft(model)

    assert draft.reasons == ("screening_unavailable",)


@pytest.mark.live
@pytest.mark.slow
async def test_writing_prompts_on_foundry(recording_model):
    draft = await _draft(recording_model)

    assert draft.reasons == ("screening_unavailable",)
