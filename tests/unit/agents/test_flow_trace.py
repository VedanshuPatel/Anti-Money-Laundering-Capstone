"""Flow traces the last triggering debit hop by hop (plan section 6.1, fixtures T-01 to T-11, B-03, B-04)."""

from fractions import Fraction
from itertools import pairwise

import pytest

from aml_agent.contracts import Flag, NotFound, RecordInvalid, ServiceUnavailable, StopReason
from tests.unit.agents._flow_worlds import Case, day, two_hop_case


def _codes(findings):
    return [flag.code for flag in findings.flags]


# ---------- T-01: the five-day window ----------
@pytest.mark.parametrize(
    ("offset", "path"),
    [
        pytest.param(0, ("CUST", "X", "Y"), id="day-0"),
        pytest.param(5, ("CUST", "X", "Y"), id="day-5"),
        pytest.param(6, ("CUST", "X"), id="day-6"),
        pytest.param(-1, ("CUST", "X"), id="day-before"),
    ],
)
async def test_trace_transfer_continues_path_only_inside_window(offset, path):
    assert (await two_hop_case(offset=offset).run()).path == path


# ---------- T-02: 85 to 100 percent ----------
@pytest.mark.parametrize(
    ("amount", "path"),
    [
        pytest.param(849, ("CUST", "X"), id="84.9-percent"),
        pytest.param(849.99, ("CUST", "X"), id="84.999-percent"),
        pytest.param(850, ("CUST", "X", "Y"), id="85-percent"),
        pytest.param(1000, ("CUST", "X", "Y"), id="100-percent"),
        pytest.param(1001, ("CUST", "X"), id="100.1-percent"),
    ],
)
async def test_trace_transfer_qualifies_only_from_85_to_100_percent(amount, path):
    assert (await two_hop_case(amount=amount).run()).path == path


async def test_trace_percentage_is_of_the_amount_last_received():
    case = Case()
    case.parties("NMB-X", "NMB-Y", "EXT-Z")
    case.pay("TX-1", "NMB-C", "NMB-X", 1000)
    case.pay("TX-2", "NMB-X", "NMB-Y", 900)
    case.pay("TX-3", "NMB-Y", "EXT-Z", 800)

    assert (await case.run()).path == ("CUST", "X", "Y", "Z")


# ---------- T-03, T-04: which transfer is followed ----------
def _choice(*transfers):
    """X has several outgoing transfers, each (tx_id, amount, offset), each to its own holder."""
    case = Case()
    case.parties("NMB-X")
    case.pay("TX-1", "NMB-C", "NMB-X")
    for tx_id, amount, offset in transfers:
        case.parties(f"EXT-{tx_id}")
        case.pay(tx_id, "NMB-X", f"EXT-{tx_id}", amount, offset)
    return case


@pytest.mark.parametrize(
    ("transfers", "followed"),
    [
        pytest.param([("TX-2", 900, 2), ("TX-3", 900, 1)], "TX-3", id="equal-amounts-earliest"),
        pytest.param([("TX-3", 900, 1), ("TX-2", 900, 1)], "TX-2", id="equal-amounts-and-dates-lowest-id"),
        pytest.param([("TX-2", 870, 0), ("TX-3", 900, 3), ("TX-4", 1400, 1)], "TX-3", id="largest-that-qualifies"),
    ],
)
async def test_trace_several_transfers_follows_one(transfers, followed):
    assert (await _choice(*transfers).run()).hops[1].tx_id == followed


async def test_trace_equal_transfers_records_the_one_not_followed():
    findings = await _choice(("TX-2", 900, 2), ("TX-3", 900, 1)).run()

    assert findings.hops[1].other_candidates == ("TX-2",)


async def test_trace_transfer_that_does_not_qualify_is_not_a_candidate():
    findings = await _choice(("TX-2", 870, 0), ("TX-3", 900, 3), ("TX-4", 1400, 1)).run()

    assert findings.hops[1].other_candidates == ("TX-2",)


# ---------- T-05, T-06: where the path ends ----------
async def test_trace_nothing_qualifies_stops_with_that_reason():
    assert (await two_hop_case(offset=6).run()).stop_reason is StopReason.NO_QUALIFYING_TRANSFER


async def test_trace_other_bank_stops_with_that_reason():
    assert (await two_hop_case().run()).stop_reason is StopReason.OTHER_BANK


async def test_trace_split_transfer_ends_the_path():
    assert (await _choice(("TX-2", 500, 1), ("TX-3", 500, 2)).run()).path == ("CUST", "X")


async def test_trace_split_transfer_is_flagged():
    findings = await _choice(("TX-2", 500, 1), ("TX-3", 500, 2)).run()

    assert findings.flags == (Flag(code="split_onward_transfer", subject_id="NMB-X"),)


async def test_trace_small_ordinary_payments_are_not_flagged_as_a_split():
    assert (await _choice(("TX-2", 100, 1), ("TX-3", 200, 2)).run()).flags == ()


# ---------- T-07, T-08, T-09: returns, loops and second accounts ----------
def _return_case(*back):
    """The customer pays X, and each account in `back` receives the money in turn."""
    case = Case()
    case.parties("NMB-X", "NMB-Y")
    case.account("CUST", "NMB-C2")
    case.account("X", "NMB-X2")
    route = ("NMB-C", *back)
    for n, (sender, receiver) in enumerate(pairwise(route), start=1):
        case.pay(f"TX-{n}", sender, receiver)
    return case


@pytest.mark.parametrize(
    ("back", "path", "stop_reason"),
    [
        pytest.param(("NMB-X", "NMB-C"), ("CUST", "X", "CUST"), StopReason.RETURNED_TO_CUSTOMER, id="same-account"),
        pytest.param(("NMB-X", "NMB-C2"), ("CUST", "X", "CUST"), StopReason.RETURNED_TO_CUSTOMER, id="second-account"),
        pytest.param(
            ("NMB-X", "NMB-Y", "NMB-C"),
            ("CUST", "X", "Y", "CUST"),
            StopReason.RETURNED_TO_CUSTOMER,
            id="after-two-holders",
        ),
        pytest.param(("NMB-X", "NMB-Y", "NMB-X"), ("CUST", "X", "Y", "X"), StopReason.LOOP, id="loop"),
        pytest.param(
            ("NMB-X", "NMB-Y", "NMB-X2"),
            ("CUST", "X", "Y", "X"),
            StopReason.NO_QUALIFYING_TRANSFER,
            id="other-account-of-an-earlier-holder-is-no-loop",
        ),
        pytest.param(
            ("NMB-C2", "NMB-X"), ("CUST", "X"), StopReason.NO_QUALIFYING_TRANSFER, id="customers-second-account-first"
        ),
        pytest.param(
            ("NMB-X", "NMB-X2", "NMB-Y"), ("CUST", "X", "Y"), StopReason.NO_QUALIFYING_TRANSFER, id="one-holder"
        ),
        pytest.param(("NMB-X", "NMB-X2", "NMB-X"), ("CUST", "X"), StopReason.LOOP, id="loop-within-one-holder"),
    ],
)
async def test_trace_repeated_holder_gives_path_and_stop_reason(back, path, stop_reason):
    findings = await _return_case(*back).run()

    assert (findings.path, findings.stop_reason) == (path, stop_reason)


async def test_trace_loop_is_flagged_with_the_repeated_account():
    findings = await _return_case("NMB-X", "NMB-Y", "NMB-X").run()

    assert findings.flags == (Flag(code="flow_loop", subject_id="NMB-X"),)


async def test_trace_return_to_customer_is_not_flagged_as_a_loop():
    assert (await _return_case("NMB-X", "NMB-C").run()).flags == ()


# ---------- T-11: depth ----------
async def test_trace_path_of_eight_holders_reaches_its_end():
    case = Case()
    accounts = [f"NMB-H{n}" for n in range(2, 8)] + ["EXT-H8"]
    case.parties(*accounts)
    route = ["NMB-C", *accounts]
    for n, (sender, receiver) in enumerate(pairwise(route), start=1):
        case.pay(f"TX-{n}", sender, receiver, 1000 - n, n)

    assert (await case.run()).path == ("CUST", "H2", "H3", "H4", "H5", "H6", "H7", "H8")


# ---------- the findings ----------
async def test_trace_credited_account_and_payment_date_come_from_the_debit():
    findings = await two_hop_case().run()

    assert (findings.credited_account, findings.payment_date) == ("NMB-X", day(0))


async def test_trace_hop_records_exact_ratio_and_days():
    hop = (await two_hop_case(amount=900, offset=3).run()).hops[1]

    assert (hop.ratio, hop.days) == (Fraction(9, 10), 3)


async def test_trace_hop_source_is_the_transaction_record():
    assert (await two_hop_case().run()).hops[1].source.record_id == "TX-2"


async def test_trace_same_alert_twice_gives_the_same_findings():
    case = _choice(("TX-2", 900, 2), ("TX-3", 900, 1))

    assert await case.run() == await case.run()


# ---------- records that can't be read (B-06, OP-28 reports the facts) ----------
def _unknown_account_case():
    case = Case()
    case.parties("NMB-X")
    case.pay("TX-1", "NMB-C", "NMB-X")
    case.pay("TX-2", "NMB-X", "EXT-UNKNOWN")
    return case


async def test_trace_unknown_account_keeps_known_holders_as_incomplete():
    findings = await _unknown_account_case().run()

    assert (findings.path, findings.stop_reason) == (("CUST", "X"), StopReason.INCOMPLETE)


async def test_trace_unknown_account_is_named_in_a_flag():
    findings = await _unknown_account_case().run()

    assert findings.flags == (Flag(code="account_unreadable", subject_id="EXT-UNKNOWN"),)


@pytest.mark.parametrize("error", [ServiceUnavailable("down"), RecordInvalid("Account", "NMB-X", ("holder_id",))])
async def test_trace_account_read_fails_is_incomplete(error):
    case = two_hop_case()
    bank = case.gateway()
    bank.fail_next("get_account", error)

    assert (await case.run(bank=bank)).stop_reason is StopReason.INCOMPLETE


async def test_trace_ledger_read_fails_keeps_known_holders_as_incomplete():
    case = two_hop_case()
    bank = case.gateway()
    bank.fail_next("list_account_transactions", ServiceUnavailable("down"))

    findings = await case.run(bank=bank)

    assert (findings.path, findings.stop_reason) == (("CUST", "X"), StopReason.INCOMPLETE)


async def test_trace_unreadable_record_and_nothing_else_qualifies_is_incomplete():
    findings = await two_hop_case(amount="not a number").run()

    assert findings.stop_reason is StopReason.INCOMPLETE


async def test_trace_unreadable_record_is_named_in_a_flag():
    findings = await two_hop_case(amount="not a number").run()

    assert findings.flags == (Flag(code="ledger_record_unreadable", subject_id="TX-2"),)


async def test_trace_outside_account_ledger_is_never_requested():
    case = two_hop_case()
    bank = case.gateway()

    await case.run(bank=bank)

    assert [call.args[0] for call in bank.calls if call.method == "list_account_transactions"] == ["NMB-X"]


# ---------- B-03: amounts that are not a payment ----------
@pytest.mark.parametrize("amount", [0, -900])
async def test_trace_zero_or_negative_transfer_is_flagged_and_not_followed(amount):
    findings = await two_hop_case(amount=amount).run()

    assert (findings.path, findings.flags) == (("CUST", "X"), (Flag(code="non_positive_amount", subject_id="TX-2"),))


async def test_trace_negative_triggering_debit_is_not_followed():
    case = Case()
    case.parties("NMB-X")
    case.pay("TX-1", "NMB-C", "NMB-X", -1000)

    assert (await case.run()).stop_reason is StopReason.INCOMPLETE


# ---------- B-04: which debit is traced ----------
def _triggering_case(*triggered):
    """TX-IN is a credit to the customer. TX-A and TX-B are its debits to A and B."""
    case = Case()
    case.parties("EXT-P", "EXT-A", "EXT-B")
    case.pay("TX-IN", "EXT-P", "NMB-C")
    case.pay("TX-A", "NMB-C", "EXT-A")
    case.pay("TX-B", "NMB-C", "EXT-B")
    case.world.alert(
        customer_id="CUST",
        account_id="NMB-C",
        triggered=triggered,
        alert_date="2026-07-30",
        review_date="2026-08-09",
        alert_id="ALR-W001",
    )
    return case


@pytest.mark.parametrize(
    ("triggered", "path", "codes"),
    [
        pytest.param(("TX-A", "TX-B"), ("CUST", "B"), [], id="the-last-one"),
        pytest.param(("TX-A", "TX-IN"), ("CUST", "A"), ["triggering_debit_inferred"], id="only-listed-debit"),
        pytest.param(("TX-A", "TX-B", "TX-IN"), ("CUST",), ["triggering_debit_unknown"], id="two-listed-debits"),
        pytest.param(("TX-IN",), ("CUST",), ["triggering_debit_unknown"], id="no-listed-debit"),
        pytest.param((), ("CUST",), ["triggering_debit_unknown"], id="empty-list"),
        pytest.param(("TX-A", "TX-NONE"), ("CUST",), ["transaction_unreadable"], id="last-one-not-found"),
    ],
)
async def test_trace_starts_from_the_customers_debit(triggered, path, codes):
    findings = await _triggering_case(*triggered).run()

    assert (findings.path, _codes(findings)) == (path, codes)


async def test_trace_without_a_debit_has_no_credited_account():
    assert (await _triggering_case().run()).credited_account is None


async def test_trace_debit_from_the_customers_other_account_is_not_the_alerts_debit():
    case = Case()
    case.parties("EXT-A")
    case.account("CUST", "NMB-C2")
    case.pay("TX-1", "NMB-C2", "EXT-A")

    assert _codes(await case.run()) == ["triggering_debit_unknown"]


async def test_trace_only_debit_among_unreadable_transactions_is_not_guessed():
    case = _triggering_case("TX-A", "TX-B", "TX-IN")
    bank = case.gateway()
    bank.fail_next("get_transaction", NotFound("TX-IN"))

    assert (await case.run(bank=bank)).path == ("CUST",)
