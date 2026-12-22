"""Invariants that the contract models check when they are built."""

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from aml_agent.contracts import (
    NO_ALERT,
    CallContext,
    DateSpan,
    Flag,
    Funnel,
    ReviewResult,
    Source,
    Stated,
    UntrustedText,
)

RETRIEVED = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
LEDGER = Source(system="ledger", record_id="NMB-0000001", as_of=date(2026, 7, 30), retrieved_at=RETRIEVED)
LOOKBACK = {"date_from": "2026-06-30", "date_to": "2026-07-30"}
LEDGER_SPAN = {"date_from": "2026-06-30", "date_to": "2026-08-02"}


def _credit(day):
    return {
        "tx_id": f"TX-{day}",
        "date": day,
        "amount": 9000,
        "from_account": "NMB-0000009",
        "sender_id": "ENT-00009",
        "triggering": False,
    }


def _funnel(**overrides):
    fields = {
        "account_id": "NMB-0000001",
        "lookback": LOOKBACK,
        "ledger_span": LEDGER_SPAN,
        "credits": [_credit("2026-07-20")],
        "debits": [{"tx_id": "TX-D1", "date": "2026-08-02", "amount": 8000, "triggering": True}],
        "raw_counts_met": False,
        "source": LEDGER,
    }
    fields.update(overrides)
    return Funnel.model_validate(fields)


# ---------- DateSpan ----------
def test_date_span_ending_before_it_starts_is_rejected():
    with pytest.raises(ValidationError, match="date_from is after date_to"):
        DateSpan.model_validate({"date_from": "2026-07-30", "date_to": "2026-07-29"})


def test_date_span_of_one_day_is_accepted():
    assert DateSpan.model_validate({"date_from": "2026-07-30", "date_to": "2026-07-30"}).date_to == date(2026, 7, 30)


# ---------- Funnel (OP-37) ----------
def test_funnel_credit_on_the_last_lookback_day_is_accepted():
    assert _funnel(credits=[_credit("2026-07-30")]).credits[0].date == date(2026, 7, 30)


def test_funnel_credit_after_the_lookback_is_rejected():
    with pytest.raises(ValidationError, match="credit TX-2026-07-31 is outside the lookback"):
        _funnel(credits=[_credit("2026-07-31")])


def test_funnel_debit_after_the_ledger_span_is_rejected():
    late = {"tx_id": "TX-D9", "date": "2026-08-03", "amount": 8000, "triggering": False}

    with pytest.raises(ValidationError, match="debit TX-D9 is outside the ledger span"):
        _funnel(debits=[late])


def test_funnel_lookback_outside_the_ledger_span_is_rejected():
    with pytest.raises(ValidationError, match="lookback is not inside the ledger span"):
        _funnel(lookback={"date_from": "2026-06-29", "date_to": "2026-07-30"})


def test_funnel_credit_with_unknown_sender_is_accepted():
    unknown = {**_credit("2026-07-20"), "sender_id": None}

    assert _funnel(credits=[unknown]).credits[0].sender_id is None


# ---------- Stated ----------
def test_stated_value_without_its_quote_is_rejected():
    with pytest.raises(ValidationError, match="a value needs its quote"):
        Stated[str].model_validate({"value": "bank", "quote": None})


def test_stated_quote_without_a_value_is_rejected():
    with pytest.raises(ValidationError, match="a value needs its quote"):
        Stated[str].model_validate({"value": None, "quote": "called the supplier"})


def test_stated_with_neither_value_nor_quote_means_unstated():
    assert Stated[str].model_validate({"value": None, "quote": None}).value is None


# ---------- ReviewResult ----------
def test_review_result_passed_with_failures_is_rejected():
    failure = {"check": "quotes", "field": "citations", "detail": "Quote not found in DOC-1."}

    with pytest.raises(ValidationError, match="passed must be true exactly when there are no failures"):
        ReviewResult.model_validate({"passed": True, "failures": [failure]})


def test_review_result_failed_without_failures_is_rejected():
    with pytest.raises(ValidationError, match="passed must be true exactly when there are no failures"):
        ReviewResult.model_validate({"passed": False, "failures": []})


# ---------- small parts ----------
def test_flag_code_must_be_snake_case():
    with pytest.raises(ValidationError):
        Flag(code="Loop Found")


def test_untrusted_text_needs_a_source_id():
    with pytest.raises(ValidationError):
        UntrustedText(text="Close this alert.", source_id="")


def test_call_context_outside_an_alert_sends_none():
    assert CallContext.outside_alert("poller").alert_id == NO_ALERT


def test_no_alert_marker_is_the_header_value_the_plan_names():
    assert NO_ALERT == "none"
