"""A draft is posted once, whatever happens after the post (ADR 0004)."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, MemoryJournal
from aml_agent.contracts import BadRequest, CallContext, NotFound, PostUnconfirmed, ServiceUnavailable
from aml_agent.pipeline.posting import Outcome, draft_hash, post_once
from tests.contract.suites.samples import draft
from tests.unit.pipeline._cases import ALERT, Run, Stopped, world

CTX = CallContext(alert_id=ALERT, component="test")


async def _post(bank, journal=None):
    return await post_once(CTX, draft(), bank=bank, journal=journal or MemoryJournal())


def _posts(bank):
    return len([call for call in bank.calls if call.method == "post_review"])


class ChangedReview(FakeBankGateway):
    """Reads each review back with one field changed."""

    def __init__(self, **changes):
        super().__init__(world())
        self._changes = changes

    async def get_review(self, ctx, review_id):
        return (await super().get_review(ctx, review_id)).model_copy(update=self._changes)


class ChangedReceipt(FakeBankGateway):
    async def post_review(self, ctx, alert_id, draft):
        return (await super().post_review(ctx, alert_id, draft)).model_copy(update={"draft_hash": "other"})


# ---------- the hash ----------
async def test_draft_hash_equals_the_hash_the_service_returns():
    note = draft().model_copy(update={"narrative": "Café — “close”"})

    receipt = await FakeBankGateway(world()).post_review(CTX, ALERT, note)

    assert draft_hash(note) == receipt.draft_hash


# ---------- one post ----------
async def test_post_once_saves_the_intent_before_it_posts():
    class Bank(FakeBankGateway):
        async def post_review(self, ctx, alert_id, draft):
            if not await journal.posted_drafts():
                raise AssertionError("posted before the journal knew")
            return await super().post_review(ctx, alert_id, draft)

    journal = MemoryJournal()

    assert await _post(Bank(world()), journal) is Outcome.POSTED


@pytest.mark.parametrize(
    ("bank", "why"),
    [
        pytest.param(ChangedReview(status="approved"), "review_not_pending", id="already-decided"),
        pytest.param(ChangedReview(draft_hash="other"), "review_not_pending", id="another-draft"),
        pytest.param(ChangedReview(alert_id="ALR-W009"), "review_not_pending", id="another-alert"),
        pytest.param(ChangedReceipt(world()), "hash_differs", id="receipt-hash"),
    ],
)
async def test_post_once_with_a_wrong_answer_holds_the_alert(bank, why):
    journal = MemoryJournal()

    await _post(bank, journal)

    assert journal.held == {ALERT: why}


@pytest.mark.parametrize(
    ("method", "error", "why"),
    [
        pytest.param("post_review", PostUnconfirmed("silence"), "post_unconfirmed", id="no-answer"),
        pytest.param("post_review", ServiceUnavailable("500"), "post_failed", id="service-error"),
        pytest.param("post_review", BadRequest("refused"), "post_failed", id="refused"),
        pytest.param("get_review", ServiceUnavailable("500"), "receipt_unconfirmed", id="read-back-fails"),
        pytest.param("get_review", NotFound("rev"), "receipt_unconfirmed", id="read-back-missing"),
    ],
)
async def test_post_once_with_a_failed_request_holds_the_alert(method, error, why):
    bank, journal = FakeBankGateway(world()), MemoryJournal()
    bank.fail_next(method, error)

    await _post(bank, journal)

    assert journal.held == {ALERT: why}


# ---------- a stop between the post and the receipt (R-02) ----------
class StopsAtReceipt(MemoryJournal):
    async def save_receipt(self, alert_id, review_id, draft_hash):
        raise Stopped


async def _stopped_at_the_receipt():
    run = Run(journal=StopsAtReceipt())
    with pytest.raises(Stopped):
        await run.start()
    return run


async def test_restart_after_a_post_with_no_receipt_posts_nothing_again():
    stopped = await _stopped_at_the_receipt()

    await Run(stopped.bank, journal=stopped.journal).start()

    assert _posts(stopped.bank) == 1


async def test_restart_after_a_post_with_no_receipt_holds_the_alert():
    stopped = await _stopped_at_the_receipt()

    await Run(stopped.bank, journal=stopped.journal).start()

    assert stopped.journal.held == {ALERT: "post_unconfirmed"}
