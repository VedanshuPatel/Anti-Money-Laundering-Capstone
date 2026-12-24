"""How Flow reads the ledger, fills the graph and resumes (plan sections 1.2 and 3.4, B-02, B-07)."""

import datetime as dt
import json

import pytest

from aml_agent.adapters.fakes import FakeBankGateway
from aml_agent.contracts import AccountLedger
from aml_agent.graph import CaseGraph
from tests.unit.agents._flow_worlds import EDITION_2026, funnel_case, two_hop_case


class _RepeatingGateway(FakeBankGateway):
    """A ledger that lists every transaction twice."""

    async def list_account_transactions(self, ctx, account_id, date_from, date_to):
        ledger = await super().list_account_transactions(ctx, account_id, date_from, date_to)
        return AccountLedger(account_id=account_id, transactions=ledger.transactions * 2)


# ---------- B-02, B-07: ledger reads ----------
async def test_ledger_read_asks_for_one_day_more_on_each_side():
    case = two_hop_case()
    bank = case.gateway()

    await case.run(bank=bank)

    reads = [call.args for call in bank.calls if call.method == "list_account_transactions"]
    assert reads == [("NMB-X", dt.date(2026, 7, 9), dt.date(2026, 7, 16))]


async def test_ledger_timestamp_on_the_last_day_continues_the_path():
    case = two_hop_case(offset=6)
    world = case.world.build()
    world["alerts"] = [_alert_row()]
    world["transactions"][1]["date"] = "2026-07-15T18:30:00"

    assert (await case.run(bank=FakeBankGateway(world))).path == ("CUST", "X", "Y")


def _alert_row():
    return {
        "alert_id": "ALR-W001",
        "customer_id": "CUST",
        "account_id": "NMB-C",
        "rule_id": "RM-07",
        "alert_date": "2026-07-30",
        "review_date": "2026-08-09",
        "triggered_transactions": ["TX-1"],
        "documents": [],
    }


async def test_ledger_repeated_transaction_is_counted_once():
    case = funnel_case((0, 1, 2, 3, 4, 5, 6))

    findings = await case.run(EDITION_2026, bank=_RepeatingGateway(case.world.build()))

    assert len(findings.funnel.credits) == 7


async def test_ledger_repeated_transaction_is_not_another_candidate():
    case = two_hop_case()
    case.alert()

    findings = await case.run(bank=_RepeatingGateway(case.world.build()))

    assert findings.hops[1].other_candidates == ()


# ---------- the graph ----------
async def test_holder_is_added_with_its_id_only():
    graph = CaseGraph("ALR-W001")

    await two_hop_case().run(graph=graph)

    assert [graph.entity(holder) for holder in ("CUST", "X", "Y")] == [{}, {}, {}]


async def test_graph_holds_every_account_on_the_path():
    graph = CaseGraph("ALR-W001")

    await two_hop_case().run(graph=graph)

    assert {account_id: graph.account(account_id).holder_id for account_id in ("NMB-X", "EXT-Y")} == {
        "NMB-X": "X",
        "EXT-Y": "Y",
    }


# ---------- resume ----------
@pytest.fixture
async def resumed():
    """Flow run once, its graph saved as JSON and restored, then Flow run again: (first, second, second's calls)."""
    case = funnel_case((0, 1, 2, 3, 4, 5, 8, 9))
    graph = CaseGraph("ALR-W001")
    first = await case.run(EDITION_2026, graph=graph)
    saved = json.loads(json.dumps(graph.snapshot()))
    bank = case.gateway()
    second = await case.run(EDITION_2026, bank=bank, graph=CaseGraph.restore("ALR-W001", saved))
    return first, second, bank.calls


async def test_resume_from_snapshot_fetches_no_record_again(resumed):
    assert resumed[2] == []


async def test_resume_from_snapshot_gives_the_same_findings(resumed):
    assert resumed[0] == resumed[1]


async def test_ledger_reader_refuses_a_known_external_account():
    from aml_agent.adapters.fakes import FakeClock
    from aml_agent.agents._ledger import LedgerReader
    from aml_agent.contracts import DateSpan, GuardrailViolation
    from tests.unit.agents._flow_worlds import CTX, PAID

    reader = LedgerReader(two_hop_case().gateway(), FakeClock(), CaseGraph("ALR-W001"), CTX)

    with pytest.raises(GuardrailViolation, match="outside the bank"):
        await reader.ledger("EXT-Y", DateSpan(date_from=PAID, date_to=PAID))
