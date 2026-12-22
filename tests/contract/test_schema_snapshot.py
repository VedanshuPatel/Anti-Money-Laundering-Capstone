"""A contract that changes without a version bump fails here (docs/contracts.md section 7)."""

import pytest

from aml_agent.contracts import CONTRACT_VERSION
from tests.contract._schema import (
    SnapshotExistsError,
    contract_schemas,
    load_snapshot,
    public_models,
    snapshot_path,
    write_snapshot,
)

SCHEMAS = contract_schemas()


# ---------- the committed snapshot ----------
def test_snapshot_exists_for_current_contract_version():
    assert snapshot_path(CONTRACT_VERSION).exists()


def test_snapshot_records_current_contract_version():
    assert load_snapshot(CONTRACT_VERSION)["contract_version"] == CONTRACT_VERSION


def test_snapshot_covers_exactly_the_public_contracts():
    assert sorted(load_snapshot(CONTRACT_VERSION)["schemas"]) == sorted(public_models())


@pytest.mark.parametrize("name", sorted(SCHEMAS), ids=str)
def test_contract_schema_equals_committed_snapshot(name):
    assert load_snapshot(CONTRACT_VERSION)["schemas"].get(name) == SCHEMAS[name]


# ---------- writing a snapshot ----------
def test_write_snapshot_refuses_to_change_an_existing_version(tmp_path):
    path = tmp_path / "contracts-9.9.9.json"
    write_snapshot(path, "9.9.9", {"Draft": {"title": "Draft"}})

    with pytest.raises(SnapshotExistsError):
        write_snapshot(path, "9.9.9", {"Draft": {"title": "Changed"}})


def test_write_snapshot_accepts_an_unchanged_rewrite(tmp_path):
    path = tmp_path / "contracts-9.9.9.json"
    write_snapshot(path, "9.9.9", {"Draft": {"title": "Draft"}})

    write_snapshot(path, "9.9.9", {"Draft": {"title": "Draft"}})

    assert path.exists()
