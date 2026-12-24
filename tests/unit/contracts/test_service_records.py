"""Reject incomplete bank records at the contract boundary."""

import pytest

from aml_agent.contracts import Document, RecordInvalid, Relationships, Review, Transaction, load_record


def test_document_without_a_source_id_cannot_supply_evidence():
    with pytest.raises(RecordInvalid) as error:
        load_record(Document, {"text": "Document with no ID."})

    assert error.value.record_id is None


def test_ledger_timestamp_with_an_invalid_time_is_not_truncated_to_a_valid_day():
    tx = {"tx_id": "T", "date": "2026-07-10T29:00", "from_account": "A", "to_account": "B", "amount_usd": 10}

    with pytest.raises(RecordInvalid) as error:
        load_record(Transaction, tx)

    assert error.value.fields == ("date",)


def test_relationships_accept_previously_validated_owner_tuples():
    record = {"entity_id": "C", "owners": ({"owner_id": "P", "pct": 42},), "directors": ()}

    saved = load_record(Relationships, record)

    assert saved.owners[0].pct == 42


def test_review_rejects_a_non_record_response():
    with pytest.raises(RecordInvalid):
        load_record(Review, "unavailable")


def test_review_preserves_canonical_fields_when_service_aliases_are_also_present():
    data = {
        "id": "other",
        "hash": "obsolete",
        "review_id": "R",
        "draft_hash": "saved",
        "draft": "{}",
        "alert_id": "A",
        "status": "pending",
        "created_at": "2026-07-01T00:00:00Z",
    }

    review = load_record(Review, data)

    assert (review.review_id, review.draft_hash) == ("R", "saved")
