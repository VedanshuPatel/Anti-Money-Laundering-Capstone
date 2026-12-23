"""Registry and KYC records in the case graph, effective ownership, and address keys (plan sections 3.4, 6.2)."""

import json
from datetime import UTC, datetime
from fractions import Fraction

import pytest

from aml_agent.contracts import KycProfile, Relationships, Source, load_entity, load_record
from aml_agent.graph import CaseGraph, Provenance, address_key, owners_of


def _provenance(record_id, system="registry"):
    source = Source(system=system, record_id=record_id, as_of=None, retrieved_at=datetime(2026, 12, 22, tzinfo=UTC))
    return Provenance(source=source, endpoint="/v1/entities/{entity_id}", asked_by="ownership")


def _graph(**companies):
    """Each company is given as its list of (owner, percent). A percent of None is one the registry doesn't state."""
    graph = CaseGraph("ALR-W001")
    for company, owners in companies.items():
        rows = [{"owner_id": owner, "pct": pct} for owner, pct in owners]
        record = load_record(Relationships, {"entity_id": company, "owners": rows, "directors": ["D"]})
        graph.add_relationships(record, _provenance(company))
    return graph


def _pct(graph, entity_id, owner_id):
    return owners_of(graph, entity_id).stakes[owner_id].pct


# ---------- records ----------
def test_entity_read_back_equals_the_record():
    company = load_entity({"entity_id": "X", "type": "company", "name": "X Ltd", "registered_address": "1 Main St"})
    graph = CaseGraph("ALR-W001")

    graph.add_entity(company, _provenance("X"))

    assert graph.entity_record("X") == company


def test_holder_added_by_flow_has_no_entity_record():
    graph = CaseGraph("ALR-W001")

    graph.add_holder("X")

    assert graph.entity_record("X") is None


def test_entity_records_lists_only_entities_that_were_read():
    graph = _graph(X=[("P", 100)])
    graph.add_entity(load_entity({"entity_id": "P", "type": "person", "name": "Pat Vale"}), _provenance("P"))

    assert list(graph.entity_records()) == ["P"]


def test_kyc_profile_read_back_equals_the_record():
    lists = {"declared_owners": [{"person_id": "P", "pct": 33.33}], "declared_directors": ["D"]}
    record = {"customer_id": "C", "kyc_as_of": "2025-01-01", "declared_related_parties": ["R"], **lists}
    profile = load_record(KycProfile, record)
    graph = CaseGraph("ALR-W001")

    graph.add_kyc(profile, _provenance("C", "kyc"))

    assert graph.kyc("C") == profile


def test_registry_records_survive_snapshot_and_restore():
    graph = _graph(X=[("H", 33.33)], H=[("P", 70)])

    restored = CaseGraph.restore("ALR-W001", json.loads(json.dumps(graph.snapshot())))

    assert owners_of(restored, "X") == owners_of(graph, "X")


# ---------- effective ownership ----------
def test_owners_of_adds_the_direct_share_to_the_share_through_a_holding_company():
    graph = _graph(X=[("H", 50), ("P", 10), ("Q", 40)], H=[("P", 60), ("Q", 40)])

    assert _pct(graph, "X", "P") == 40


def test_owners_of_keeps_exact_fractions():
    graph = _graph(X=[("H", 33.33), ("Q", 66.67)], H=[("P", 33.33), ("Q", 66.67)])

    assert _pct(graph, "X", "P") == Fraction(3333, 100) * Fraction(3333, 10000)


def test_owners_of_names_every_chain():
    graph = _graph(X=[("H", 50), ("P", 50)], H=[("P", 100)])

    assert owners_of(graph, "X").stakes["P"].chains == (("H", "P"), ("P",))


def test_owners_of_follows_five_levels_and_split_chains():
    halves = {f"H{n}": [(f"H{n + 1}", 50), ("Q", 50)] for n in range(1, 3)}
    graph = _graph(X=[("H1", 50), ("K1", 50)], **halves, H3=[("P", 100)], K1=[("K2", 25), ("Q", 75)], K2=[("P", 100)])

    assert _pct(graph, "X", "P") == 25


def test_owners_of_counts_each_circular_chain_once():
    graph = _graph(A=[("B", 20), ("P", 80)], B=[("A", 20), ("Q", 80)])

    assert (_pct(graph, "A", "P"), _pct(graph, "A", "Q")) == (80, 16)


def test_owners_of_names_where_a_chain_came_back():
    graph = _graph(A=[("B", 20), ("P", 80)], B=[("A", 20), ("Q", 80)])

    assert owners_of(graph, "A").cycles == ("A",)


def test_owners_of_share_behind_an_unstated_percentage_is_open():
    graph = _graph(X=[("H", None), ("P", 40)], H=[("P", 100)])
    stake = owners_of(graph, "X").stakes["P"]

    assert (stake.pct, stake.open_chains) == (40, (("H", "P"),))


def test_owners_of_an_unread_company_has_no_stakes():
    assert owners_of(CaseGraph("ALR-W001"), "X").stakes == {}


# ---------- OP-18: addresses ----------
@pytest.mark.parametrize(
    "written",
    [
        pytest.param("12 HARBOR LN, SUITE 4B, AUSTIN, TX 78701", id="capitals"),
        pytest.param(" 12  Harbor Ln,Suite 4B,  Austin, TX 78701", id="spacing"),
        pytest.param("12 Harbor Ln. Suite 4-B; Austin TX. 78701", id="punctuation"),
        pytest.param("12 Harbor Ln, Suite #4B, Austin, T.X. 78701", id="initials-and-number-sign"),
    ],
)
def test_address_key_ignores_capitals_spacing_and_punctuation(written):
    assert address_key(written) == address_key("12 Harbor Ln, Suite 4B, Austin, TX 78701")


@pytest.mark.parametrize(
    ("one", "other"),
    [
        pytest.param("12 Harbor Ln", "12 Harbor Lane", id="abbreviation"),
        pytest.param("Unit 1, 23 Main St", "Unit 12, 3 Main St", id="digits-that-would-run-together"),
        pytest.param("12 Harbor Ln, Suite 4", "12 Harbor Ln, Suite 5", id="another-suite"),
    ],
)
def test_address_key_keeps_different_addresses_apart(one, other):
    assert address_key(one) != address_key(other)


# ---------- First-read provenance ----------
def test_graph_is_distinct_from_its_serialised_snapshot():
    graph = _graph(X=[("P", 25)])

    assert graph != graph.snapshot()


def test_registry_source_is_unavailable_for_a_holder_not_yet_read():
    graph = CaseGraph("ALR-W001")
    graph.add_holder("X")

    with pytest.raises(KeyError, match="no entity record"):
        graph.record_source("X", "entity")


def test_adding_the_same_company_again_cannot_change_its_name_or_address():
    graph = CaseGraph("ALR-W001")
    company = {"entity_id": "X", "type": "company", "name": "X Ltd", "registered_address": "1 Main St"}
    graph.add_entity(load_entity(company), _provenance("X"))
    saved = graph.snapshot()

    graph.add_entity(load_entity({**company, "name": "New Name", "registered_address": "8 Elm St"}), _provenance("X"))

    assert graph.snapshot() == saved


def test_repeated_relationships_cannot_add_later_owners():
    graph = _graph(X=[("P", 25)])
    update = load_record(Relationships, {"entity_id": "X", "owners": [{"owner_id": "Q", "pct": 55}], "directors": []})

    graph.add_relationships(update, _provenance("X"))

    assert set(owners_of(graph, "X").stakes) == {"P"}


def test_repeated_kyc_profile_keeps_the_original_disclosure():
    graph = CaseGraph("ALR-W001")
    data = {"customer_id": "C", "kyc_as_of": "2026-01-01", "declared_owners": [], "declared_directors": []}
    first = load_record(KycProfile, {**data, "declared_related_parties": ["R"]})
    graph.add_kyc(first, _provenance("C", "kyc"))
    update = load_record(KycProfile, {**data, "declared_related_parties": []})

    graph.add_kyc(update, _provenance("C", "kyc"))

    assert graph.kyc("C") == first
