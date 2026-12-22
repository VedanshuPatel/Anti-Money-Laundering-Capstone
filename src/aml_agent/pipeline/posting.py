"""Post one draft, once, and read it back (plan §3.2 step 9, ADR 0004)."""

import json
from enum import StrEnum
from hashlib import sha256

from aml_agent.contracts import BankError, CallContext, Draft, PostUnconfirmed
from aml_agent.ports import BankGateway, Journal


class Outcome(StrEnum):
    POSTED = "posted"
    """The review was read back as pending, with our hash."""
    HELD = "held"
    """An operator must look. Nothing is posted again."""
    STOPPED = "stopped"
    """The review date has no alert procedure in force (client, Q1)."""


def draft_hash(draft: Draft) -> str:
    """The service's own hash of a draft (tools/runtime.py)."""
    text = json.dumps(draft.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(text.encode()).hexdigest()


async def post_once(ctx: CallContext, draft: Draft, *, bank: BankGateway, journal: Journal) -> Outcome:
    """`mark_post_started` is saved first. Whatever goes wrong after it, the alert is held and never posted again."""
    expected = draft_hash(draft)
    await journal.mark_post_started(draft.alert_id, draft, expected)
    try:
        receipt = await bank.post_review(ctx, draft.alert_id, draft)
    except PostUnconfirmed:
        return await _hold(journal, draft, "post_unconfirmed")
    except BankError:
        return await _hold(journal, draft, "post_failed")
    await journal.save_receipt(draft.alert_id, receipt.review_id, receipt.draft_hash)
    if receipt.draft_hash != expected:
        return await _hold(journal, draft, "hash_differs")
    try:
        review = await bank.get_review(ctx, receipt.review_id)
    except BankError:
        return await _hold(journal, draft, "receipt_unconfirmed")
    if review.status != "pending" or review.draft_hash != expected or review.alert_id != draft.alert_id:
        return await _hold(journal, draft, "review_not_pending")
    await journal.mark_receipt_confirmed(draft.alert_id)
    return Outcome.POSTED


async def _hold(journal: Journal, draft: Draft, why: str) -> Outcome:
    await journal.hold_for_operator(draft.alert_id, why)
    return Outcome.HELD
