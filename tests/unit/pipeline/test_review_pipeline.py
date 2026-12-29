"""Actual writer, reviewer and posting boundary. Only external calls are scripted."""

import json
from dataclasses import replace

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryJournal, MemoryTraceSink
from aml_agent.agents.citations import NEUTRAL_CLAIM
from aml_agent.agents.writer_fields import WRITER_FIELDS, only
from aml_agent.contracts import CaseProse, Decision, GuardrailViolation, ModelUnavailable, QuoteSupport, ReviewResult
from aml_agent.pipeline.alert import AlertPipeline, Parts
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.agents._writing import review_for
from tests.unit.pipeline._cases import ALERT, EXPLANATION, PROMPTS, answers, world
from tests.unit.policy._config import RULINGS, TABLE, live_policies


def _opinion(call):
    data = json.loads(next(b.content.text for b in call.data if b.label == "decision"))
    for verdict in data["verdicts"]:
        verdict["evidence"] = []  # The prompt excludes the retrieval timestamps.
    return review_for(Decision.model_validate(data))


def _prose(text):
    return CaseProse(
        reasoning=text,
        innocent_explanation="A loan repayment is plausible.",
        assumptions="This assumes the records are complete. A missing record could change the result.",
        next_check="Check the loan balance with the analyst.",
        follow_ups=(),
    )


def _verdict(verdict):
    def answer(call):
        pairs = json.loads(call.data[0].content.text)
        return QuoteSupport.model_validate({"checks": [{"index": p["index"], "verdict": verdict} for p in pairs]})

    return answer


def _grounded(call):
    return call.output_model.model_validate({"issues": []})


def _finding(excerpt, kind="unsupported"):
    # Only the model verdict is scripted. The real reviewer must locate the passage and route the repair.
    def answer(call):
        issue = {"kind": kind, "excerpt": excerpt, "detail": "The evidence does not establish intent."}
        return call.output_model.model_validate({"issues": [issue]})

    return answer


def _run(prose, judges, *, narratives=None, review=None):
    model = FakeModelClient(
        {
            **answers(),
            "policy_review": [_opinion],
            "case_writer": [_prose(text) for text in prose],
            "quote_support": judges,
            "narrative_support": narratives if narratives is not None else [_grounded] * 2,
        }
    )
    journal, prompts = MemoryJournal(), PromptRegistry(PROMPTS)
    parts = Parts.from_agents(model, prompts)
    pipeline = AlertPipeline(
        bank=FakeBankGateway(world()),
        model=model,
        journal=journal,
        trace=MemoryTraceSink(),
        clock=FakeClock(),
        prompts=prompts,
        settings_table=TABLE,
        rulings=RULINGS,
        parts=replace(parts, start_review=lambda: review) if review else parts,
    )
    return pipeline, journal, model


BAD = "We already contacted the customer."
GOOD = "The document describes a loan repayment."
UNSUPPORTED = "The customer deliberately concealed the payment."


async def test_reviewer_unsupported_intent_only_posts_repaired_reasoning():
    pipeline, journal, _ = _run(
        [UNSUPPORTED, GOOD], [_verdict("supported")] * 2, narratives=[_finding(UNSUPPORTED), _grounded]
    )

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert (GOOD in posted.narrative, UNSUPPORTED in posted.narrative) == (True, False)


def _blocks(model, prompt_id, index=0):
    call = [call for call in model.calls if call.prompt.prompt_id == prompt_id][index]
    return {block.label: json.loads(block.content.text) for block in call.data}


@pytest.mark.parametrize("prompt_id", ["case_writer", "narrative_support"])
async def test_ledger_amounts_keep_their_currency_in_narrative_evidence(prompt_id):
    pipeline, _, model = _run([GOOD], [_verdict("supported")])

    await pipeline.run(ALERT)
    (hop,) = _blocks(model, prompt_id)["findings"]["flow"]["hops"]

    assert {key: value for key, value in hop.items() if key.startswith("amount")} == {"amount_usd": "800"}


async def test_narrative_support_sees_the_final_note_against_the_writers_evidence():
    pipeline, journal, model = _run([GOOD], [_verdict("supported")])

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()
    writer, judge = _blocks(model, "case_writer"), _blocks(model, "narrative_support")

    # The judge may see more findings than the writer, never fewer or other ones.
    assert only(judge["findings"], WRITER_FIELDS) == writer["findings"]
    assert judge == {
        **writer,
        "findings": judge["findings"],
        "policies": _current_policies(),
        "screening_dates": {"PAYEEHOUSE": ["2026-01-01"]},
        "narrative": posted.narrative,
        "follow_ups": [],
    }


def _current_policies():
    from datetime import date

    from aml_agent.policy.editions import policies_in_force

    return policies_in_force(live_policies(), date(2026, 8, 9))


async def test_narrative_rewrite_reuses_unchanged_supported_citations():
    pipeline, journal, model = _run(
        [UNSUPPORTED, GOOD], [_verdict("supported")], narratives=[_finding(UNSUPPORTED), _grounded]
    )

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert (GOOD in posted.narrative, [c.prompt.prompt_id for c in model.calls].count("quote_support")) == (True, 1)


async def test_unsupported_narrative_returns_the_disputed_passage_to_the_writer():
    pipeline, _, model = _run(
        [UNSUPPORTED, GOOD], [_verdict("supported")] * 2, narratives=[_finding(UNSUPPORTED), _grounded]
    )

    await pipeline.run(ALERT)
    (failure,) = _blocks(model, "case_writer", 1)["findings"]["review_failures"]

    assert failure == {
        "check": "narrative_support",
        "field": "narrative",
        "detail": f'unsupported: "{UNSUPPORTED}" The evidence does not establish intent.',
    }


async def test_citation_repair_still_allows_a_narrative_rewrite():
    pipeline, journal, _ = _run(
        [UNSUPPORTED, GOOD],
        [_verdict("insufficient"), _verdict("supported"), _verdict("supported")],
        narratives=[_finding(UNSUPPORTED), _grounded],
    )

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert GOOD in posted.narrative


async def test_prohibited_paraphrase_gets_one_repair_before_a_reviewed_code_note():
    claim = "We phoned the customer."
    pipeline, _, model = _run(
        [claim] * 3, [_verdict("supported")] * 3, narratives=[_finding(claim, "prohibited")] * 2 + [_grounded]
    )

    await pipeline.run(ALERT)
    notes = [call for call in model.calls if call.prompt.prompt_id == "narrative_support"]

    assert [claim in _blocks(model, "narrative_support", i)["narrative"] for i in range(len(notes))] == [
        True,
        True,
        False,
    ]


async def test_code_note_after_conduct_repairs_keeps_the_supported_citations():
    claim = "We phoned the customer."
    # Only the corrected citations pass. A conduct repair must never resubmit the originals.
    pipeline, journal, _ = _run(
        [claim] * 2,
        [_verdict("insufficient"), _verdict("supported")],
        narratives=[_finding(claim, "prohibited")] * 2 + [_grounded],
    )

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert {item.claim for item in posted.citations} == {"The source contains this statement."}


async def test_code_note_prohibited_claim_stops_submission():
    pipeline, _, _ = _run(
        [BAD] * 2, [_verdict("supported")], narratives=[_finding("The recorded findings", "prohibited")]
    )

    with pytest.raises(GuardrailViolation):
        await pipeline.run(ALERT)


@pytest.mark.parametrize("kind", ["unsupported", "contradicted"])
async def test_repeated_objection_to_fixed_wording_posts_one_code_note(kind):
    # All three writer drafts and the code note share the same verified timeline.
    pipeline, journal, _ = _run(
        [GOOD] * 3, [_verdict("supported")], narratives=[_finding("Funds followed the path", kind)] * 4
    )

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert "Assessment. The recorded findings" in posted.narrative


async def test_narrative_outage_after_accepted_citation_repair_keeps_the_repair():
    pipeline, journal, _ = _run(
        [UNSUPPORTED, GOOD],
        [_verdict("insufficient")],
        narratives=[_finding(UNSUPPORTED), ModelUnavailable("offline")],
    )

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert {item.claim for item in posted.citations} == {NEUTRAL_CLAIM}


@pytest.mark.parametrize("excerpt", [UNSUPPORTED, "Funds followed the path"], ids=["writer", "timeline"])
async def test_narrative_objection_then_outage_posts_only_the_code_note(excerpt):
    pipeline, journal, _ = _run(
        [UNSUPPORTED, GOOD],
        [_verdict("supported")],
        narratives=[_finding(excerpt), ModelUnavailable("offline")],
    )

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert "Assessment. The recorded findings" in posted.narrative


async def test_prohibited_claim_then_outage_still_stops_submission():
    claim = "We phoned the customer."
    pipeline, _, _ = _run(
        [claim, GOOD], [_verdict("supported")], narratives=[_finding(claim, "prohibited"), ModelUnavailable("offline")]
    )

    with pytest.raises(GuardrailViolation):
        await pipeline.run(ALERT)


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


async def test_claims_the_judge_refused_are_never_posted():
    judge = Refuser()
    pipeline, journal, _ = _run([GOOD], [judge])

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert judge.refused & {(item.claim, item.quote) for item in posted.citations} == set()


async def test_replaced_citations_that_are_refused_too_are_never_posted():
    # Our own reviewer never refuses a replaced citation. The pipeline must not rely on that.
    seen = []

    async def refuse_every_citation(draft, facts, sources, parameters, opinion):
        seen.append(draft.citations)
        failures = [
            {"check": "quote_support", "field": f"citations[{i}].claim", "detail": "refused"}
            for i in range(len(draft.citations))
        ]
        return ReviewResult.model_validate({"passed": False, "failures": failures})

    pipeline, journal, _ = _run([GOOD], [], review=refuse_every_citation)

    with pytest.raises(GuardrailViolation, match="no draft"):
        await pipeline.run(ALERT)

    first, replaced = seen
    assert (first != replaced, await journal.posted_drafts()) == (True, ())


async def test_refused_claims_are_replaced_without_asking_the_writer_or_the_judge_again():
    pipeline, _, model = _run([GOOD] * 3, [_verdict("insufficient")] * 4)

    await pipeline.run(ALERT)
    calls = [c.prompt.prompt_id for c in model.calls]

    assert (calls.count("case_writer"), calls.count("quote_support")) == (1, 1)


async def test_one_insufficient_claim_is_replaced_without_rewriting_or_losing_its_source():
    def reject_document(call):
        pairs = json.loads(call.data[0].content.text)
        return QuoteSupport.model_validate(
            {
                "checks": [
                    {"index": p["index"], "verdict": "insufficient" if p["quote"] == EXPLANATION else "supported"}
                    for p in pairs
                ]
            }
        )

    pipeline, journal, model = _run([GOOD] * 2, [reject_document])

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()
    (citation,) = [item for item in posted.citations if item.source_id == "DOC-000001"]

    assert (
        sum(c.prompt.prompt_id == "case_writer" for c in model.calls),
        (citation.claim, citation.quote),
        GOOD in posted.narrative,
    ) == (1, (NEUTRAL_CLAIM, EXPLANATION), True)


class Refuser:
    """Refuses every pair, and keeps the pairs."""

    def __init__(self):
        self.refused = set()

    def __call__(self, call):
        self.refused |= {(pair["claim"], pair["quote"]) for pair in json.loads(call.data[0].content.text)}
        return _verdict("insufficient")(call)


async def test_judge_that_would_refuse_the_neutral_claim_too_does_not_stop_the_alert():
    # ALR-D028, live on 2026-12-28: the judge can't see the source, so it refused the replacement as well.
    def refuse_the_document(call):
        pairs = json.loads(call.data[0].content.text)
        verdicts = {True: "insufficient", False: "supported"}
        checks = [{"index": p["index"], "verdict": verdicts[p["quote"] == EXPLANATION]} for p in pairs]
        return QuoteSupport.model_validate({"checks": checks})

    pipeline, journal, _ = _run([GOOD], [refuse_the_document] * 2)

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert GOOD in posted.narrative


async def test_judge_outage_uses_a_code_note_after_the_deterministic_checks():
    pipeline, journal, _ = _run([GOOD], [ModelUnavailable("judge unavailable")])

    await pipeline.run(ALERT)
    (posted,) = await journal.posted_drafts()

    assert (GOOD in posted.narrative, bool(posted.citations)) == (False, True)


async def test_an_outage_after_a_rejection_posts_nothing_unreviewed():
    pipeline, journal, _ = _run([GOOD] * 2, [_verdict("contradicted")], narratives=[ModelUnavailable("offline")])

    with pytest.raises(GuardrailViolation):
        await pipeline.run(ALERT)

    assert await journal.posted_drafts() == ()
