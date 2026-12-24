"""Reject a misconfigured prompt or a provider returning another agent's output."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeModelClient, WorldBuilder
from aml_agent.agents import documents
from aml_agent.agents.articles import ArticleReader
from aml_agent.agents.case_writer import CaseWriter, build_draft
from aml_agent.agents.narrative_support import NarrativeJudge
from aml_agent.agents.policy_review import CaseSources, PolicyReviewer
from aml_agent.agents.quote_support import QuoteJudge
from aml_agent.contracts import CallContext, ConfigInvalid, ModelResult, PreflightAnswer, UntrustedText, Usage
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.agents._articles import story
from tests.unit.agents._writing import PROMPTS, review_for
from tests.unit.policy._facts import POLICIES, case, decision

POLICY = UntrustedText(text="Use the evidence in the supplied record.", source_id="POL-TEST")
SOURCES = CaseSources(POLICIES)


class _WrongAnswer:
    """Simulate an adapter that returned a validated preflight answer for a different call."""

    async def complete(self, call):
        return ModelResult[PreflightAnswer](
            parsed=PreflightAnswer(ready=True),
            provider="fake",
            model="fake",
            usage=Usage(input_tokens=0, output_tokens=0),
            duration_ms=0,
            tries=1,
            replayed=False,
        )


async def _read_article(model, prompts):
    record, _ = story()
    ctx = CallContext(alert_id="A", component="screening")
    await ArticleReader(model, prompts, POLICY).read(ctx, record)


async def _compare_activity(model, prompts):
    facts = case()
    comparison = documents.FunnelComparison(
        credit_count=12, sender_count=10, counts_met=True, outflow_met=True, expected_activity=POLICY
    )
    await documents.run(
        facts.alert,
        bank=FakeBankGateway(WorldBuilder().build()),
        model=model,
        prompts=prompts,
        credited_account=facts.flow.credited_account,
        payment_date=facts.flow.payment_date,
        policy_reference=POLICY,
        previous=facts.documents,
        comparison=comparison,
    )


async def _review_policy(model, prompts):
    facts = case()
    await PolicyReviewer(model, prompts).review(facts, decision(facts), SOURCES)


async def _write(model, prompts):
    facts = case()
    answer = decision(facts)
    await CaseWriter(model, prompts).write(facts, answer, review_for(answer), SOURCES)


async def _check_quotes(model, prompts):
    facts = case()
    answer = decision(facts)
    draft = build_draft(facts, answer, review_for(answer), SOURCES)
    await QuoteJudge(model, prompts).check(draft.alert_id, draft.citations)


async def _check_note(model, prompts):
    facts = case()
    answer = decision(facts)
    opinion = review_for(answer)
    draft = build_draft(facts, answer, opinion, SOURCES)
    await NarrativeJudge(model, prompts).check(
        draft, facts, answer, opinion, policies=SOURCES.policy_texts(facts, answer)
    )


AGENTS = {
    "article_facts": _read_article,
    "funnel_activity": _compare_activity,
    "policy_review": _review_policy,
    "case_writer": _write,
    "quote_support": _check_quotes,
    "narrative_support": _check_note,
}


@pytest.mark.parametrize("prompt", AGENTS, ids=list(AGENTS))
async def test_agent_rejects_incompatible_prompt_before_sending_data(tmp_path, prompt):
    source = (PROMPTS.directory / f"{prompt}.toml").read_text()
    output_name = PROMPTS.load(prompt).output_model.__name__
    wrong = source.replace(f'output_model = "{output_name}"', 'output_model = "PreflightAnswer"')
    (tmp_path / f"{prompt}.toml").write_text(wrong)

    with pytest.raises(ConfigInvalid, match=r"Expected|output model"):
        await AGENTS[prompt](FakeModelClient({}), PromptRegistry(tmp_path))


@pytest.mark.parametrize("prompt", AGENTS, ids=list(AGENTS))
async def test_agent_rejects_an_answer_for_another_prompt(prompt):
    with pytest.raises(ConfigInvalid, match=r"Unexpected .*output"):
        await AGENTS[prompt](_WrongAnswer(), PROMPTS)
