"""Flow lists the funnel's raw ledger facts and checks the raw counts (plan section 6.6 stage 1, OP-19, OP-37)."""

import datetime as dt

import pytest

from aml_agent.contracts import DateSpan, Flag, NotFound, ServiceUnavailable
from tests.unit.agents._flow_worlds import ALERTED, EDITION_2025, EDITION_2026, PAID, Case, day, funnel_case

EIGHT_IN_TEN_DAYS = (0, 1, 2, 3, 4, 5, 8, 9)


# ---------- U-01: the counts ----------
@pytest.mark.parametrize(
    ("offsets", "senders", "met"),
    [
        pytest.param(EIGHT_IN_TEN_DAYS, 6, True, id="eight-credits-six-senders"),
        pytest.param(EIGHT_IN_TEN_DAYS[1:], 6, False, id="seven-credits"),
        pytest.param(EIGHT_IN_TEN_DAYS, 5, False, id="five-senders"),
        pytest.param((-8, 0, 1, 2, 3, 4, 5, 6, 7), 6, True, id="a-later-span-counts"),
    ],
)
async def test_funnel_raw_counts(offsets, senders, met):
    assert (await funnel_case(offsets, senders).run(EDITION_2026)).funnel.raw_counts_met is met


# ---------- OP-19: the edge of the ten days ----------
@pytest.mark.parametrize(
    ("last", "met"),
    [
        pytest.param(9, True, id="nine-days-apart"),
        pytest.param(10, True, id="ten-days-apart"),
        pytest.param(11, False, id="eleven-days-apart"),
    ],
)
async def test_funnel_first_and_last_credit_ten_days_apart_are_within_ten_days(last, met):
    offsets = (0, 1, 2, 3, 4, 5, 6, last)

    assert (await funnel_case(offsets).run(EDITION_2026)).funnel.raw_counts_met is met


# ---------- OP-37: what is listed ----------
async def test_funnel_absent_when_the_edition_has_no_funnel_test():
    assert (await funnel_case(EIGHT_IN_TEN_DAYS).run(EDITION_2025)).funnel is None


async def test_funnel_spans_are_the_lookback_and_three_days_after_it():
    funnel = (await funnel_case(EIGHT_IN_TEN_DAYS).run(EDITION_2026)).funnel

    assert (funnel.lookback, funnel.ledger_span) == (
        DateSpan(date_from=dt.date(2026, 6, 30), date_to=ALERTED),
        DateSpan(date_from=dt.date(2026, 6, 30), date_to=dt.date(2026, 8, 2)),
    )


def _edge_case():
    """Credits and debits around the edges of the lookback (30 June to 30 July) and the ledger span (2 August)."""
    case = Case()
    case.parties("EXT-Y", "EXT-S")
    for tx_id, date in (("C-29JUN", "2026-06-29"), ("C-30JUN", "2026-06-30"), ("C-30JUL", "2026-07-30")):
        case.world.transaction("EXT-S", "NMB-C", 100, date, tx_id=tx_id)
    case.world.transaction("EXT-S", "NMB-C", 100, "2026-07-31", tx_id="C-31JUL")
    case.world.transaction("NMB-C", "EXT-Y", 100, "2026-08-02", tx_id="D-02AUG")
    case.world.transaction("NMB-C", "EXT-Y", 100, "2026-08-03", tx_id="D-03AUG")
    case.pay("TX-1", "NMB-C", "EXT-Y")
    return case


async def test_funnel_credits_are_those_in_the_lookback():
    funnel = (await _edge_case().run(EDITION_2026)).funnel

    assert [credit.tx_id for credit in funnel.credits] == ["C-30JUN", "C-30JUL"]


async def test_funnel_debits_run_to_three_days_after_the_lookback():
    funnel = (await _edge_case().run(EDITION_2026)).funnel

    assert [debit.tx_id for debit in funnel.debits] == ["TX-1", "D-02AUG"]


async def test_funnel_credit_names_its_sender():
    funnel = (await funnel_case(EIGHT_IN_TEN_DAYS).run(EDITION_2026)).funnel

    assert [credit.sender_id for credit in funnel.credits[:3]] == ["S0", "S1", "S2"]


async def test_funnel_marks_the_triggering_transactions():
    funnel = (await funnel_case(EIGHT_IN_TEN_DAYS).run(EDITION_2026)).funnel

    assert [item.tx_id for item in (*funnel.credits, *funnel.debits) if item.triggering] == ["TX-C00", "TX-1"]


# ---------- records that can't be read ----------
async def test_funnel_sender_account_unreadable_has_no_sender():
    case = funnel_case(EIGHT_IN_TEN_DAYS)
    case.pay("TX-Z", "EXT-UNKNOWN", "NMB-C", 100, 9)

    funnel = (await case.run(EDITION_2026)).funnel

    assert [credit.sender_id for credit in funnel.credits if credit.tx_id == "TX-Z"] == [None]


async def test_funnel_unreadable_sender_accounts_still_count_in_the_raw_counts():
    case = funnel_case(EIGHT_IN_TEN_DAYS, senders=5)
    case.pay("TX-Z", "EXT-UNKNOWN", "NMB-C", 100, 9)

    assert (await case.run(EDITION_2026)).funnel.raw_counts_met is True


async def test_funnel_ledger_unreadable_leaves_no_funnel_and_a_flag():
    case = funnel_case(EIGHT_IN_TEN_DAYS)
    bank = case.gateway()
    bank.fail_next("list_account_transactions", ServiceUnavailable("down"))

    findings = await case.run(EDITION_2026, bank=bank)

    assert (findings.funnel, findings.flags) == (None, (Flag(code="funnel_ledger_unreadable", subject_id="NMB-C"),))


async def test_funnel_is_listed_when_the_trace_is_incomplete():
    case = funnel_case(EIGHT_IN_TEN_DAYS)
    bank = case.gateway()
    bank.fail_next("get_transaction", NotFound("TX-1"))

    assert (await case.run(EDITION_2026, bank=bank)).funnel.raw_counts_met is True


# ---------- B-03 ----------
async def test_funnel_non_positive_credit_is_not_counted():
    case = funnel_case(EIGHT_IN_TEN_DAYS[1:])
    case.pay("TX-Z", "EXT-S0", "NMB-C", -100, 9)

    assert (await case.run(EDITION_2026)).funnel.raw_counts_met is False


async def test_funnel_non_positive_credit_is_not_listed():
    case = funnel_case(EIGHT_IN_TEN_DAYS)
    case.pay("TX-Z", "EXT-S0", "NMB-C", -100, 9)

    assert "TX-Z" not in [credit.tx_id for credit in (await case.run(EDITION_2026)).funnel.credits]


async def test_funnel_non_positive_credit_is_flagged():
    case = funnel_case(EIGHT_IN_TEN_DAYS)
    case.pay("TX-Z", "EXT-S0", "NMB-C", 0, 9)

    assert (await case.run(EDITION_2026)).flags == (Flag(code="non_positive_amount", subject_id="TX-Z"),)


def test_fixture_dates_put_the_credits_inside_the_lookback():
    assert PAID <= day(11) <= ALERTED


async def test_funnel_does_not_treat_a_customer_account_outside_the_bank_as_no_activity():
    from aml_agent.adapters.fakes import FakeBankGateway

    case = funnel_case(EIGHT_IN_TEN_DAYS)
    world = case.world.build()
    world["accounts"]["NMB-C"]["in_bank"] = False

    findings = await case.run(EDITION_2026, bank=FakeBankGateway(world))

    assert Flag(code="funnel_ledger_unreadable", subject_id="NMB-C") in findings.flags
