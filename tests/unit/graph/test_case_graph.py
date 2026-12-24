"""The case graph: what it holds, how tracing asks it, and snapshot and restore (plan section 3.4)."""

import datetime as dt
import json
from datetime import UTC, datetime
from fractions import Fraction

import pytest

from aml_agent.contracts import Account, DateSpan, GuardrailViolation, InvalidRecord, Source, Transaction
from aml_agent.graph import CaseGraph, EdgeKind, NodeKind, Provenance, qualifying_transfers

RETRIEVED = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
JULY = DateSpan(date_from=dt.date(2026, 7, 1), date_to=dt.date(2026, 7, 31))


def _provenance(record_id, endpoint="/v1/accounts"):
    source = Source(system="ledger", record_id=record_id, as_of=None, retrieved_at=RETRIEVED)
    return Provenance(source=source, endpoint=endpoint, asked_by="flow")


def _tx(tx_id, amount="1000.10", date="2026-07-10", from_account="NMB-1", to_account="EXT-2"):
    return Transaction.model_validate(
        {
            "tx_id": tx_id,
            "date": date,
            "from_account": from_account,
            "to_account": to_account,
            "amount_usd": amount,
            "reference": "Invoice 7",
        }
    )


def _graph():
    graph = CaseGraph("ALR-W001")
    account = Account(account_id="NMB-1", holder_id="ENT-1", in_bank=True, bank="Northmarsh Bank")
    graph.add_account(account, _provenance("NMB-1"))
    graph.add_transaction(_tx("TX-1"), _provenance("TX-1"))
    unreadable = InvalidRecord(record_type="Transaction", record_id="TX-9", fields=("date",))
    graph.add_ledger_read("NMB-1", JULY, (unreadable,), _provenance("NMB-1"))
    return graph


# ---------- records ----------
def test_account_read_back_equals_the_record():
    account = Account(account_id="NMB-1", holder_id="ENT-1", in_bank=True, bank="Northmarsh Bank")

    assert _graph().account("NMB-1") == account


def test_account_known_only_from_a_transfer_is_not_a_read_account():
    assert _graph().account("EXT-2") is None


def test_transaction_read_back_equals_the_record():
    assert _graph().transaction("TX-1") == _tx("TX-1")


def test_transaction_added_twice_keeps_the_first():
    graph = _graph()

    graph.add_transaction(_tx("TX-1", amount="5"), _provenance("TX-1"))

    assert [tx.amount_usd for tx in graph.outgoing("NMB-1", JULY)] == [_tx("TX-1").amount_usd]


def test_transaction_keeps_its_provenance():
    assert _graph().provenance("TX-1") == _provenance("TX-1")


def test_holder_node_has_its_id_and_no_type():
    assert _graph().entity("ENT-1") == {}


def test_entity_not_in_the_graph_is_none():
    assert _graph().entity("ENT-9") is None


def test_transfers_are_listed_by_date_then_id():
    graph = CaseGraph("ALR-W001")
    for tx_id, date in (("TX-3", "2026-07-02"), ("TX-1", "2026-07-03"), ("TX-2", "2026-07-02")):
        graph.add_transaction(_tx(tx_id, date=date), _provenance(tx_id))

    assert [tx.tx_id for tx in graph.outgoing("NMB-1", JULY)] == ["TX-2", "TX-3", "TX-1"]


def test_transfers_outside_the_span_are_left_out():
    graph = _graph()
    graph.add_transaction(_tx("TX-2", date="2026-08-01"), _provenance("TX-2"))

    assert [tx.tx_id for tx in graph.incoming("EXT-2", JULY)] == ["TX-1"]


# ---------- ledger reads ----------
def test_ledger_read_covers_a_span_inside_it():
    span = DateSpan(date_from=dt.date(2026, 7, 5), date_to=dt.date(2026, 7, 31))

    assert _graph().ledger_read("NMB-1", span) is not None


def test_ledger_read_does_not_cover_a_day_past_it():
    span = DateSpan(date_from=dt.date(2026, 7, 5), date_to=dt.date(2026, 8, 1))

    assert _graph().ledger_read("NMB-1", span) is None


# ---------- schema ----------
def test_node_kinds_are_those_of_the_architecture():
    assert {kind.value for kind in NodeKind} == {"entity", "account", "address", "list_entry", "article"}


def test_edge_from_the_wrong_kind_of_node_is_refused():
    graph = _graph()

    with pytest.raises(ValueError, match="OWNS runs from entity to entity"):
        graph.add_edge(EdgeKind.OWNS, (NodeKind.ACCOUNT, "NMB-1"), (NodeKind.ENTITY, "ENT-1"), _provenance("ENT-1"))


# ---------- snapshot and restore ----------
def test_restored_snapshot_equals_the_graph_saved():
    graph = _graph()

    assert CaseGraph.restore("ALR-W001", json.loads(json.dumps(graph.snapshot()))) == graph


def test_graphs_with_different_records_are_not_equal():
    other = _graph()
    other.add_transaction(_tx("TX-2"), _provenance("TX-2"))

    assert other != _graph()


def test_snapshot_does_not_change_when_the_graph_does():
    graph = _graph()
    snapshot = graph.snapshot()
    before = json.dumps(snapshot)

    graph.add_ledger_read("NMB-1", JULY, (), _provenance("NMB-1"))

    assert json.dumps(snapshot) == before


def test_restore_of_another_alerts_snapshot_is_refused():
    with pytest.raises(GuardrailViolation, match="ALR-W001"):
        CaseGraph.restore("ALR-W002", _graph().snapshot())


# ---------- the tracing query ----------
def _qualifying(*outgoing):
    received = _tx("TX-0", amount=1000, from_account="NMB-0", to_account="NMB-1")
    found = qualifying_transfers(received, outgoing, window_days=5, min_pct=Fraction(85), max_pct=Fraction(100))
    return [tx.tx_id for tx in found]


def test_qualifying_transfers_are_largest_then_earliest_then_lowest_id():
    outgoing = (
        _tx("TX-4", amount=900, date="2026-07-12"),
        _tx("TX-3", amount=900, date="2026-07-11"),
        _tx("TX-2", amount=900, date="2026-07-11"),
        _tx("TX-1", amount=870, date="2026-07-10"),
        _tx("TX-5", amount=950, date="2026-07-15"),
    )

    assert _qualifying(*outgoing) == ["TX-5", "TX-2", "TX-3", "TX-4", "TX-1"]


def test_qualifying_transfers_leave_out_the_transfer_received():
    assert _qualifying(_tx("TX-0", amount=1000)) == []


def test_duplicate_directorship_keeps_the_source_of_the_first_edge():
    graph = CaseGraph("ALR-W001")
    director, company = (NodeKind.ENTITY, "P"), (NodeKind.ENTITY, "C")
    graph.add_edge(EdgeKind.DIRECTS, director, company, _provenance("first"))
    before = graph.snapshot()

    graph.add_edge(EdgeKind.DIRECTS, director, company, _provenance("second"))

    assert graph.snapshot() == before
