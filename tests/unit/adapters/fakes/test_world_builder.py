"""The world builder makes a bank world in the kit's format, which tools/runtime.py can serve."""

import json
import re

import pytest

from aml_agent.adapters.fakes import WorldBuilder
from tests.unit.adapters.fakes._kit import kit_runtime


def _small_world():
    world = WorldBuilder(name="small")
    person = world.person("Ilse Marrow", date_of_birth="1980-02-03", nationality="Arvenia")
    company = world.company("Corran Mills Ltd", owners=[(person, 60)], directors=[person])
    account = world.account(company, in_bank=True)
    other = world.account(company, in_bank=False)
    tx = world.transaction(account, other, 1200, "2026-06-01")
    document = world.document("Invoice INV-1.")
    world.kyc(company, kyc_as_of="2025-11-16")
    world.alert(
        customer_id=company,
        account_id=account,
        triggered=[tx],
        documents=[document],
        alert_date="2026-06-02",
        review_date="2026-06-09",
    )
    world.list_entry("Ilse Marrow", date_of_birth="1980-02-03", nationality="Arvenia")
    world.fault("Corran Mills Ltd", failures="always")
    return world


# ---------- the kit's format ----------
def test_built_world_loads_in_the_kits_service(tmp_path):
    (tmp_path / "dataset.json").write_text(json.dumps(_small_world().build()), encoding="utf-8")

    data = kit_runtime().Data(tmp_path)

    assert sorted(data.alerts) == ["ALR-W001"]


def test_built_world_is_screened_by_the_kits_service():
    listing = _small_world().build()["screening_list"]

    assert [hit["entry_id"] for hit in kit_runtime().screen(listing, "Ilse Marrow")] == ["EXR-00001"]


def test_built_fault_is_keyed_by_the_services_normalized_name():
    assert list(_small_world().build()["faults"]) == ["corran mills"]


def test_company_owners_are_written_as_the_kit_writes_them():
    world = WorldBuilder()
    person = world.person("A Person")

    company = world.company("A Company LLC", owners=[(person, 60)])

    assert world.build()["entities"][company]["owners"] == [{"owner_id": person, "pct": 60}]


def test_optional_field_not_given_is_left_out_of_the_record():
    world = WorldBuilder()

    person = world.person("A Person")

    assert "date_of_birth" not in world.build()["entities"][person]


# ---------- IDs ----------
def test_generated_entity_id_has_the_kits_form():
    assert re.fullmatch(r"ENT-\d{5}", WorldBuilder().person("A Person"))


def test_generated_account_id_at_the_bank_starts_with_nmb():
    world = WorldBuilder()

    assert world.account(world.person("A Person"), in_bank=True).startswith("NMB-")


def test_generated_account_id_outside_the_bank_starts_with_ext():
    world = WorldBuilder()

    assert world.account(world.person("A Person"), in_bank=False).startswith("EXT-")


def test_an_id_given_twice_is_refused():
    world = WorldBuilder()
    world.person("A Person", entity_id="ENT-00001")

    with pytest.raises(ValueError, match="ENT-00001 is already in the world"):
        world.person("Another Person", entity_id="ENT-00001")


def test_build_returns_a_copy_the_test_can_change():
    world = _small_world()
    first = world.build()

    first["alerts"].clear()

    assert len(world.build()["alerts"]) == 1


def test_generated_document_id_skips_an_explicitly_reserved_id():
    world = WorldBuilder()
    world.document("First", doc_id="DOC-000001")

    assigned = world.document("Second")

    assert assigned == "DOC-000002"
