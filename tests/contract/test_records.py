"""Service records ignore unknown fields and fail on a missing required one, for that record only (plan §10.2, B-01)."""

from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from aml_agent.contracts import (
    AlertDetail,
    Company,
    KycProfile,
    Person,
    RecordInvalid,
    Relationships,
    Review,
    Transaction,
    UntrustedText,
    load_entity,
    load_record,
    load_records,
)

TRANSACTION = {
    "tx_id": "TX-0000001",
    "date": "2026-05-23",
    "from_account": "NMB-0000001",
    "to_account": "EXT-0000002",
    "amount_usd": 324800,
    "reference": "Invoice INV-1",
}
ALERT = {
    "alert_id": "ALR-T001",
    "customer_id": "ENT-00001",
    "account_id": "NMB-0000001",
    "rule_id": "RM-07",
    "alert_date": "2026-07-30",
    "review_date": "2026-08-09",
    "narrative": "Alert text written by the bank.",
    "triggered_transactions": ["TX-0000000", "TX-0000001"],
    "documents": ["DOC-000001"],
}
PERSON = {"entity_id": "ENT-00003", "type": "person", "name": "A Person", "nationality": "Arvenia", "city": "Houston"}
COMPANY = {
    "entity_id": "ENT-00002",
    "type": "company",
    "name": "A Company LLC",
    "jurisdiction": "Corvant",
    "registration_id": "CVT-1",
    "registered_address": "1 Main Street",
    "activity": "Trading",
    "incorporated": "2019-04-02",
    "registry_as_of": "2026-05-15",
}
KYC = {
    "customer_id": "ENT-00001",
    "legal_name": "Customer Ltd",
    "kyc_as_of": "2025-11-16",
    "declared_owners": [{"person_id": "ENT-00003", "pct": 70}],
    "declared_directors": ["ENT-00003"],
    "declared_related_parties": [],
    "expected_activity": "Receipts from commercial clients.",
    "expected_monthly_credits_usd": 150000,
}
REVIEW_ROW = {
    "id": "rev_000000000001",
    "alert_id": "ALR-T001",
    "draft": "{}",
    "hash": "abc",
    "status": "pending",
    "reviewer": None,
    "created_at": "2026-12-21T10:00:00.000+00:00",
    "decided_at": None,
}


def _without(record, field):
    return {key: value for key, value in record.items() if key != field}


# ---------- one record ----------
def test_record_with_an_extra_field_loads():
    assert load_record(Transaction, {**TRANSACTION, "channel": "wire"}).tx_id == "TX-0000001"


def test_record_missing_a_required_field_raises_record_invalid():
    with pytest.raises(RecordInvalid):
        load_record(Transaction, _without(TRANSACTION, "amount_usd"))


def test_record_invalid_names_the_missing_field():
    with pytest.raises(RecordInvalid) as caught:
        load_record(Transaction, _without(TRANSACTION, "amount_usd"))

    assert caught.value.fields == ("amount_usd",)


def test_record_invalid_names_the_record():
    with pytest.raises(RecordInvalid) as caught:
        load_record(Transaction, _without(TRANSACTION, "amount_usd"))

    assert (caught.value.record_type, caught.value.record_id) == ("Transaction", "TX-0000001")


def test_record_with_an_unreadable_value_raises_record_invalid():
    with pytest.raises(RecordInvalid):
        load_record(Transaction, {**TRANSACTION, "amount_usd": "about three hundred"})


def test_record_that_is_not_an_object_raises_record_invalid():
    with pytest.raises(RecordInvalid):
        load_record(Transaction, ["TX-0000001"])


def test_amount_written_as_text_loads_as_exact_decimal():
    assert load_record(Transaction, {**TRANSACTION, "amount_usd": "120.10"}).amount_usd == Decimal("120.10")


@pytest.mark.parametrize("written", ["2026-05-23T14:30:00", "2026-05-23 14:30", "2026-05-23T23:59:59Z"])
def test_transaction_timestamp_loads_as_its_date_part(written):
    assert load_record(Transaction, {**TRANSACTION, "date": written}).date == date(2026, 5, 23)


@pytest.mark.parametrize("written", ["05/06/2026", "2026-05-23Tnoon", "2026-02-30T10:00:00", ""])
def test_transaction_unreadable_date_is_rejected(written):
    with pytest.raises(RecordInvalid):
        load_record(Transaction, {**TRANSACTION, "date": written})


def test_record_date_loads_as_date():
    assert load_record(Transaction, TRANSACTION).date == date(2026, 5, 23)


def test_record_free_text_is_untrusted_and_names_its_record():
    assert load_record(AlertDetail, ALERT).narrative == UntrustedText(
        text="Alert text written by the bank.", source_id="ALR-T001"
    )


def test_record_missing_a_descriptive_field_loads_with_none():
    assert load_record(Person, PERSON).date_of_birth is None


def test_kyc_profile_missing_its_declared_related_parties_raises_record_invalid():
    with pytest.raises(RecordInvalid):
        load_record(KycProfile, _without(KYC, "declared_related_parties"))


def test_ownership_percentage_loads_as_exact_fraction():
    record = {"entity_id": "ENT-00002", "owners": [{"owner_id": "ENT-00003", "pct": "33.4"}], "directors": []}

    assert load_record(Relationships, record).owners[0].pct == Fraction(167, 5)


@pytest.mark.parametrize(
    "stated",
    [
        pytest.param({}, id="missing"),
        pytest.param({"pct": None}, id="null"),
        pytest.param({"pct": "about half"}, id="not-a-number"),
        pytest.param({"pct": 140}, id="above-100"),
        pytest.param({"pct": -5}, id="negative"),
    ],
)
def test_owner_without_a_usable_percentage_is_kept_apart(stated):
    owners = [{"owner_id": "ENT-00003", **stated}, {"owner_id": "ENT-00004", "pct": 40}]

    record = load_record(Relationships, {"entity_id": "ENT-00002", "owners": owners, "directors": []})

    assert ([owner.owner_id for owner in record.owners], record.owners_without_pct) == (["ENT-00004"], ("ENT-00003",))


def test_owner_without_an_id_makes_the_record_invalid():
    record = {"entity_id": "ENT-00002", "owners": [{"pct": 40}], "directors": []}

    with pytest.raises(RecordInvalid):
        load_record(Relationships, record)


def test_ownership_percentage_sent_as_json_float_keeps_its_written_digits():
    record = {"entity_id": "ENT-00002", "owners": [{"owner_id": "ENT-00003", "pct": 33.4}], "directors": []}

    assert load_record(Relationships, record).owners[0].pct == Fraction(167, 5)


def test_amount_sent_as_json_float_keeps_its_written_digits():
    assert load_record(Transaction, {**TRANSACTION, "amount_usd": 120.1}).amount_usd == Decimal("120.1")


def test_review_row_loads_the_service_column_names():
    review = load_record(Review, REVIEW_ROW)

    assert (review.review_id, review.draft_hash) == ("rev_000000000001", "abc")


# ---------- entities ----------
def test_entity_of_type_person_loads_as_person():
    assert isinstance(load_entity(PERSON), Person)


def test_entity_of_type_company_loads_as_company():
    assert isinstance(load_entity(COMPANY), Company)


def test_entity_of_unknown_type_raises_record_invalid():
    with pytest.raises(RecordInvalid):
        load_entity({**PERSON, "type": "trust"})


# ---------- a list of records ----------
def test_load_records_keeps_the_valid_records():
    valid, _ = load_records(Transaction, [TRANSACTION, _without(TRANSACTION, "date")])

    assert [record.tx_id for record in valid] == ["TX-0000001"]


def test_load_records_names_the_invalid_record():
    broken = {**_without(TRANSACTION, "date"), "tx_id": "TX-0000009"}

    _, invalid = load_records(Transaction, [TRANSACTION, broken])

    assert [(item.record_id, item.fields) for item in invalid] == [("TX-0000009", ("date",))]
