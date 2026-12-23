"""OP-36 and OP-42: an alert that can't be finished still ends with a draft. The note and the rules are real."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryJournal, MemoryTraceSink
from aml_agent.contracts import ModelInvalidOutput, ModelUnavailable, RecordingMissing, RecordInvalid, Step
from aml_agent.pipeline.alert import AlertPipeline
from aml_agent.pipeline.posting import Outcome
from aml_agent.prompts.registry import PromptRegistry
from tests.contract.suites.samples import alert_row
from tests.unit.pipeline._cases import ALERT, PROMPTS, Stopped, StoppingJournal, answers, world
from tests.unit.pipeline.test_review_pipeline import GOOD, _grounded, _opinion, _prose, _verdict
from tests.unit.policy._config import RULINGS, TABLE

ROW = alert_row(ALERT).model_copy(update={"customer_id": "CUST"})
BEFORE_THE_DRAFT = [step for step in Step if step is not Step.DRAFT]
LISTED = "PAYEEHOUSE Ltd"


def _pipeline(journal, *, bank=None, opinion=_opinion):
    model = FakeModelClient(
        {
            **answers(),
            "policy_review": [opinion] * 2,
            "case_writer": [_prose(GOOD)],
            "quote_support": [_verdict("supported")],
            "narrative_support": [_grounded],
        }
    )
    return AlertPipeline(
        bank=bank or FakeBankGateway(world()),
        model=model,
        journal=journal,
        trace=MemoryTraceSink(),
        clock=FakeClock(),
        prompts=PromptRegistry(PROMPTS),
        settings_table=TABLE,
        rulings=RULINGS,
    )


async def _given_up(step=None, *, why="alert_failed", bank=None):
    """Work the alert up to `step`, then give it up. Without a step nothing was saved."""
    journal = StoppingJournal(step)
    pipeline = _pipeline(journal, bank=bank)
    if step is not None:
        with pytest.raises(Stopped):
            await pipeline.run(ALERT)
    outcome = await pipeline.give_up(ROW, why)
    drafts = await journal.posted_drafts()
    return outcome, drafts[0] if drafts else None, journal


# ---------- stopped after each step ----------
@pytest.mark.parametrize("step", [None, *BEFORE_THE_DRAFT])
async def test_give_up_after_any_step_posts_an_escalation(step):
    outcome, draft, _ = await _given_up(step)

    assert (outcome, draft.disposition) == (Outcome.POSTED, "escalate")


@pytest.mark.parametrize("step", [None, *BEFORE_THE_DRAFT])
async def test_give_up_after_any_step_says_first_that_it_was_not_finished(step):
    _, draft, _ = await _given_up(step)

    assert "was not finished because it failed twice" in draft.narrative.splitlines()[0]


@pytest.mark.parametrize("step", BEFORE_THE_DRAFT)
async def test_give_up_after_any_step_needs_no_bare_draft(step):
    """A bare draft means the reviewer refused the one built from the saved steps."""
    _, _, journal = await _given_up(step)

    assert journal.exceptions == []


@pytest.mark.parametrize(
    ("step", "codes"),
    [
        pytest.param(Step.EDITIONS, ("payee_authority", "screening_unavailable"), id="nothing-found"),
        pytest.param(Step.SCREENING, ("payee_authority",), id="every-check-done"),
        pytest.param(Step.SECOND_READS, ("payee_authority",), id="only-the-draft-missing"),
    ],
)
async def test_give_up_gives_the_codes_of_the_checks_that_were_not_finished(step, codes):
    _, draft, _ = await _given_up(step)

    assert draft.reasons == codes


async def test_give_up_before_screening_ended_reports_it_as_unavailable():
    _, draft, _ = await _given_up(Step.DOCUMENTS)

    assert draft.screening_result == "unavailable"


async def test_give_up_keeps_a_reason_that_was_found():
    _, draft, _ = await _given_up(Step.SCREENING, bank=FakeBankGateway(world(listed=LISTED)))

    assert draft.reasons == ("sanctions_exposure",)


async def test_give_up_with_a_finished_draft_posts_that_draft():
    _, draft, _ = await _given_up(Step.DRAFT)

    assert GOOD in draft.narrative


async def test_give_up_at_the_deadline_says_the_time_ended():
    _, draft, _ = await _given_up(Step.FLOW, why="deadline_reached")

    assert "because the time for the run ended" in draft.narrative.splitlines()[0]


# ---------- the record can't be used ----------
def _unreadable_alert():
    bank = FakeBankGateway(world())
    bank.fail_next("get_alert", RecordInvalid("AlertDetail", ALERT, ("documents",)), times=99)
    return bank


async def test_give_up_with_an_unreadable_alert_posts_what_the_row_says():
    _, draft, _ = await _given_up(bank=_unreadable_alert())

    assert (draft.flow_path, draft.reasons, draft.screening_result) == (
        ("CUST",),
        ("screening_unavailable",),
        "unavailable",
    )


async def test_give_up_with_an_unreadable_alert_records_an_exception():
    _, _, journal = await _given_up(bank=_unreadable_alert())

    assert journal.exceptions == [(ALERT, "bare_draft", "RecordInvalid")]


# ---------- what is never posted ----------
async def test_give_up_before_2025_posts_nothing():
    outcome, draft, _ = await _given_up(bank=FakeBankGateway(world(review_date="2024-12-31")))

    assert (outcome, draft) == (Outcome.STOPPED, None)


async def test_give_up_after_a_post_began_holds_the_alert():
    journal = MemoryJournal()
    pipeline = _pipeline(journal)
    await pipeline.run(ALERT)

    assert await pipeline.give_up(ROW, "deadline_reached") is Outcome.HELD


# ---------- OP-42: the policy review fails ----------
FAILURES = [
    pytest.param(ModelInvalidOutput("bad quote"), id="bad-answer"),
    pytest.param(ModelUnavailable("no answer"), id="no-answer"),
]


async def _with_failed_review(error):
    journal = MemoryJournal()
    await _pipeline(journal, opinion=error).run(ALERT)
    (draft,) = await journal.posted_drafts()
    return draft


@pytest.mark.parametrize("error", FAILURES)
async def test_run_with_a_failed_policy_review_keeps_the_decision(error):
    assert (await _with_failed_review(error)).disposition == "close"


@pytest.mark.parametrize("error", FAILURES)
async def test_run_with_a_failed_policy_review_still_uses_the_writer(error):
    assert GOOD in (await _with_failed_review(error)).narrative


@pytest.mark.parametrize("error", FAILURES)
async def test_run_with_a_failed_policy_review_says_so_near_the_top(error):
    draft = await _with_failed_review(error)

    assert "second check against the policy text was not completed" in draft.narrative.splitlines()[1]


async def test_run_with_no_recording_of_the_policy_review_fails():
    with pytest.raises(RecordingMissing):
        await _pipeline(MemoryJournal(), opinion=RecordingMissing("none")).run(ALERT)
