"""Run the real BP-09 agents through BP-12 with a scripted model and an in-memory bank."""

import json

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryTraceSink
from aml_agent.agents.case_writer import CaseWriter, build_draft
from aml_agent.agents.policy_review import PolicyReviewer
from aml_agent.contracts import CaseProse, Decision, ModelRefused, ModelUnavailable, Step
from aml_agent.observability.summary import CODE_NOTE, REVIEWER, WRITER_NOTE
from aml_agent.pipeline.alert import AlertPipeline
from aml_agent.pipeline.parts import Parts
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.agents._writing import review_for
from tests.unit.pipeline._cases import (
    ALERT,
    ARTICLE_OF,
    EXPLANATION,
    PROMPTS,
    REFUSED,
    StandInReviewer,
    Stopped,
    StoppingJournal,
    answers,
    world,
)
from tests.unit.policy._config import RULINGS, TABLE

PROSE = CaseProse(
    reasoning="The payment matches a stated purpose.",
    innocent_explanation="It may be an ordinary loan repayment.",
    assumptions="This assumes the records are complete. A missing record could change the result.",
    next_check="The analyst should reconcile the loan balance.",
    follow_ups=(),
)


def _block(call, label):
    return json.loads(next(block.content.text for block in call.data if block.label == label))


def _model(**given):
    # Only the model's answers are scripted. The review uses the decision from this run.
    def respond(call):
        # Retrieval clocks are intentionally absent from model input. The fake only needs the rule IDs.
        data = _block(call, "decision")
        for verdict in data["verdicts"]:
            verdict["evidence"] = []
        return review_for(Decision.model_validate(data))

    return FakeModelClient(
        {
            **answers(),
            "policy_review": [respond],
            "case_writer": [PROSE, PROSE.model_copy(update={"reasoning": "The corrected assessment."}), PROSE],
            **given,
        }
    )


def _pipeline(model, journal, *reviews, bank=None, trace=None, queue=None):
    prompts = PromptRegistry(PROMPTS)
    return AlertPipeline(
        bank=bank or FakeBankGateway(world()),
        model=model,
        journal=journal,
        trace=trace or MemoryTraceSink(),
        clock=FakeClock(),
        prompts=prompts,
        settings_table=TABLE,
        rulings=RULINGS,
        queue=queue,
        parts=Parts(
            policy_review=PolicyReviewer(model, prompts).review,
            case_writer=CaseWriter(model, prompts).write,
            start_review=lambda: StandInReviewer(*reviews).review,
            code_note=build_draft,
        ),
    )


async def test_pipeline_uses_the_original_document_and_article_for_review_and_citations():
    model, journal = _model(), StoppingJournal()

    await _pipeline(model, journal).run(ALERT)
    (draft,) = await journal.posted_drafts()
    call = next(c for c in model.calls if c.prompt.prompt_id == "policy_review")
    facts = _block(call, "case_facts")
    quotes = {c.source_id: c.quote for c in draft.citations}

    assert (
        facts["document_texts"]["DOC-000001"],
        facts["article_texts"]["MED-00001"]["text"],
        quotes["DOC-000001"],
        quotes["MED-00001"],
    ) == (
        EXPLANATION,
        ARTICLE_OF["MED-00001"].subject_name.quote,
        EXPLANATION,
        ARTICLE_OF["MED-00001"].subject_name.quote,
    )


async def test_pipeline_reviews_all_effective_families_but_posts_only_the_two_engine_ids():
    model, journal = _model(), StoppingJournal()

    await _pipeline(model, journal).run(ALERT)
    (draft,) = await journal.posted_drafts()
    policies = _block(next(c for c in model.calls if c.prompt.prompt_id == "policy_review"), "policies")

    assert (
        "POL-KYC-REFRESH-2026" in policies,
        "POL-RETAIL-2026" in policies,
        "POL-ALERT-2025" in policies,
        "POL-SCREEN-2024" in policies,
        draft.policy_ids,
    ) == (
        True,
        True,
        False,
        False,
        ("POL-ALERT-2026", "POL-SCREEN-2026"),
    )


async def test_real_writer_recommends_a_refresh_for_a_discrepancy_on_closure():
    data = world()
    data["kyc"]["CUST"]["declared_directors"] = ["OmittedDirector"]
    journal = StoppingJournal()

    await _pipeline(_model(), journal, bank=FakeBankGateway(data)).run(ALERT)
    (draft,) = await journal.posted_drafts()

    assert (draft.disposition, "POL-KYC-REFRESH-2026" in draft.narrative) == ("close", True)


async def test_repair_sends_only_the_rejected_checks_to_the_next_writer_call():
    model, journal = _model(), StoppingJournal()

    await _pipeline(model, journal, REFUSED).run(ALERT)
    first, repair = [c for c in model.calls if c.prompt.prompt_id == "case_writer"]
    (draft,) = await journal.posted_drafts()

    assert (
        "review_failures" in _block(first, "findings"),
        _block(repair, "findings")["review_failures"],
        "The corrected assessment." in draft.narrative,
    ) == (
        False,
        REFUSED.model_dump(mode="json")["failures"],
        True,
    )


async def test_code_note_after_exhausted_repairs_uses_the_same_sources():
    model, journal = _model(), StoppingJournal()

    await _pipeline(model, journal, REFUSED, REFUSED, REFUSED).run(ALERT)
    (draft,) = await journal.posted_drafts()

    assert {c.source_id for c in draft.citations} == {"DOC-000001", "MED-00001", *draft.policy_ids}


@pytest.mark.parametrize("step", [Step.DECISION, Step.SECOND_READS], ids=str)
async def test_restart_keeps_original_sources_without_repeating_completed_fetches(step):
    journal = StoppingJournal(step)
    with pytest.raises(Stopped):
        await _pipeline(_model(), journal).run(ALERT)
    bank = FakeBankGateway(world())

    await _pipeline(_model(), journal, bank=bank).run(ALERT)
    (draft,) = await journal.posted_drafts()
    fetches = [c.method for c in bank.calls if c.method in {"get_document", "get_article", "get_policy"}]

    assert ({c.source_id for c in draft.citations}, sorted(fetches)) == (
        {"DOC-000001", "MED-00001", *draft.policy_ids},
        ["get_article", "get_document"] if step == Step.DECISION else [],
    )


# ---------- who wrote the note (plan §9.3) ----------
@pytest.mark.parametrize(
    ("answers_given", "expected"),
    [
        pytest.param([PROSE], WRITER_NOTE, id="the-writer-answers"),
        pytest.param([ModelUnavailable("down")], CODE_NOTE, id="the-writer-is-down"),
        pytest.param([ModelRefused("no"), ModelRefused("no")], CODE_NOTE, id="the-writer-refuses-twice"),
    ],
)
async def test_pipeline_traces_a_note_the_writer_left_to_code_as_code_built(answers_given, expected):
    model, trace = _model(case_writer=answers_given), MemoryTraceSink()

    await _pipeline(model, StoppingJournal(), trace=trace).run(ALERT)

    assert [entry.input_source for entry in trace.entries(ALERT) if entry.agent == REVIEWER] == [expected]


async def test_rejected_citation_after_a_failed_repair_cannot_start_another_repair_loop():
    from aml_agent.contracts import GuardrailViolation, ReviewCheck, ReviewFailure, ReviewResult

    rejected = ReviewFailure(check=ReviewCheck.QUOTE_SUPPORT, field="citations[0].claim", detail="Insufficient")
    quote_failure = ReviewResult(passed=False, failures=(rejected,))
    journal = StoppingJournal()
    # The neutral citation clears the first objection, but the revised note fails the facts check.
    pipeline = _pipeline(_model(), journal, quote_failure, REFUSED, quote_failure)

    with pytest.raises(GuardrailViolation, match="no draft"):
        await pipeline.run(ALERT)


async def test_pipeline_lists_other_queued_alerts_for_the_same_customer():
    from aml_agent.contracts import AlertQueue, AlertSummary

    data = world()
    queued = AlertQueue(
        alerts=(
            AlertSummary.model_validate(data["alerts"][0]),
            AlertSummary.model_validate({**data["alerts"][0], "alert_id": "ALR-0002"}),
            AlertSummary.model_validate({**data["alerts"][0], "alert_id": "ALR-0003", "customer_id": "OTHER"}),
        ),
        invalid=(),
    )
    journal = StoppingJournal()

    await _pipeline(_model(), journal, queue=lambda: queued).run(ALERT)
    (draft,) = await journal.posted_drafts()

    assert "Other queued alerts for CUST include ALR-0002." in draft.narrative
