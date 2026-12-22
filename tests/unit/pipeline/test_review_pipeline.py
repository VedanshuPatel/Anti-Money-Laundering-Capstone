"""Actual writer, reviewer and posting boundary. Only external calls are scripted."""

import json

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryJournal, MemoryTraceSink
from aml_agent.contracts import CaseProse, Decision, GuardrailViolation, ModelUnavailable, QuoteSupport
from aml_agent.pipeline.alert import AlertPipeline
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.agents._writing import review_for
from tests.unit.pipeline._cases import ALERT, PROMPTS, answers, world
from tests.unit.policy._config import RULINGS, TABLE


def _opinion(call):
    data = json.loads(next(b.content.text for b in call.data if b.label == "decision"))
    for verdict in data["verdicts"]:
        verdict["evidence"] = []  # The prompt excludes the retrieval timestamps.
    return review_for(Decision.model_validate(data))


def _prose(text):
    return CaseProse(
        reasoning=text,
        innocent_explanation="A loan repayment is plausible.",
        next_check="Check the loan balance with the analyst.",
        follow_ups=(),
    )


def _verdict(verdict):
    def answer(call):
        pairs = json.loads(call.data[0].content.text)
        return QuoteSupport.model_validate({"checks": [{"index": p["index"], "verdict": verdict} for p in pairs]})

    return answer


def _run(prose, judges):
    model = FakeModelClient(
        {
            **answers(),
            "policy_review": [_opinion],
            "case_writer": [_prose(text) for text in prose],
            "quote_support": judges,
        }
    )
    journal = MemoryJournal()
    pipeline = AlertPipeline(
        bank=FakeBankGateway(world()),
        model=model,
        journal=journal,
        trace=MemoryTraceSink(),
        clock=FakeClock(),
        prompts=PromptRegistry(PROMPTS),
        settings_table=TABLE,
        rulings=RULINGS,
    )
    return pipeline, journal, model


BAD = "We already contacted the customer."
GOOD = "The document describes a loan repayment."


async def test_reviewer_returns_the_exact_failed_field_and_only_the_repaired_draft_is_posted():
    pipeline, journal, model = _run([BAD, GOOD], [_verdict("supported")])

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()
    writes = [c for c in model.calls if c.prompt.prompt_id == "case_writer"]
    findings = next(b for b in writes[-1].data if b.label == "findings")
    (failure,) = json.loads(findings.content.text)["review_failures"]

    assert (
        failure["check"],
        failure["field"],
        bool(failure["detail"]),
        GOOD in posted.narrative,
        BAD in posted.narrative,
    ) == (
        "facts",
        "narrative",
        True,
        True,
        False,
    )


@pytest.mark.parametrize(
    ("invalid", "attempts"),
    [("We received USD 9,888.50.", 3), (BAD, 2)],
    ids=["two-factual-repairs", "one-role-repair"],
)
async def test_unsuccessful_repairs_trigger_a_reviewed_code_note(invalid, attempts):
    pipeline, journal, model = _run([invalid] * 3, [_verdict("supported")])

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()
    calls = [c.prompt.prompt_id for c in model.calls]

    assert (calls.count("case_writer"), calls.count("quote_support"), invalid in posted.narrative) == (
        attempts,
        1,
        False,
    )


async def test_unsupported_citations_cannot_be_posted_by_the_fallback():
    pipeline, journal, model = _run([GOOD] * 3, [_verdict("insufficient")] * 4)

    with pytest.raises(GuardrailViolation):
        await pipeline.run(ALERT)

    calls = [c.prompt.prompt_id for c in model.calls]
    assert (await journal.posted_drafts(), calls.count("case_writer"), calls.count("quote_support")) == ((), 1, 2)


async def test_one_insufficient_claim_is_replaced_without_rewriting_or_losing_its_source():
    def reject_document(call):
        pairs = json.loads(call.data[0].content.text)
        return QuoteSupport.model_validate(
            {
                "checks": [
                    {"index": p["index"], "verdict": "insufficient" if "customer" in p["claim"] else "supported"}
                    for p in pairs
                ]
            }
        )

    pipeline, journal, model = _run([GOOD] * 2, [reject_document, _verdict("supported")])

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()
    first, second = [json.loads(c.data[0].content.text) for c in model.calls if c.prompt.prompt_id == "quote_support"]
    (changed,) = [i for i, item in enumerate(first) if item != second[i]]
    citation = posted.citations[changed]

    assert (
        sum(c.prompt.prompt_id == "case_writer" for c in model.calls),
        citation.source_id,
        citation.quote,
        citation.claim,
        GOOD in posted.narrative,
    ) == (1, "DOC-000001", first[changed]["quote"], second[changed]["claim"], True)


async def test_judge_outage_uses_a_code_note_after_the_deterministic_checks():
    pipeline, journal, _ = _run([GOOD], [ModelUnavailable("judge unavailable")])

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert (GOOD in posted.narrative, bool(posted.citations)) == (False, True)


async def test_an_outage_does_not_erase_a_rejection_of_the_same_evidence():
    pipeline, journal, _ = _run([GOOD] * 2, [_verdict("contradicted"), ModelUnavailable("offline")])

    with pytest.raises(GuardrailViolation):
        await pipeline.run(ALERT)

    assert await journal.posted_drafts() == ()
