"""Our contracts are immutable and reject unknown fields. Service records are immutable and ignore them."""

import pytest
from pydantic import ValidationError

from aml_agent.contracts import Contract, Draft, ServiceRecord
from tests.contract._schema import public_models

MODELS = public_models()
CONTRACTS = sorted(name for name, model in MODELS.items() if issubclass(model, Contract))
RECORDS = sorted(name for name, model in MODELS.items() if issubclass(model, ServiceRecord))
DRAFT = {
    "alert_id": "ALR-T001",
    "disposition": "close",
    "reasons": [],
    "policy_ids": ["POL-ALERT-2026", "POL-SCREEN-2026"],
    "flow_path": ["ENT-00001", "ENT-00002"],
    "beneficial_owners": [],
    "screening_result": "clear",
    "adverse_media": "none",
    "citations": [],
    "follow_ups": [],
    "narrative": "Recommendation: close.",
}


def test_every_public_model_is_a_contract_or_a_service_record():
    assert sorted(set(MODELS) - set(CONTRACTS) - set(RECORDS)) == []


@pytest.mark.parametrize("name", CONTRACTS, ids=str)
def test_contract_is_frozen(name):
    assert MODELS[name].model_config.get("frozen") is True


@pytest.mark.parametrize("name", CONTRACTS, ids=str)
def test_contract_forbids_unknown_fields(name):
    assert MODELS[name].model_config.get("extra") == "forbid"


@pytest.mark.parametrize("name", RECORDS, ids=str)
def test_service_record_is_frozen(name):
    assert MODELS[name].model_config.get("frozen") is True


@pytest.mark.parametrize("name", RECORDS, ids=str)
def test_service_record_ignores_unknown_fields(name):
    assert MODELS[name].model_config.get("extra") == "ignore"


def test_contract_rejects_an_unknown_field():
    with pytest.raises(ValidationError, match=r"Extra inputs are not permitted"):
        Draft.model_validate({**DRAFT, "confidence": 0.9})


def test_assigning_to_a_contract_field_raises():
    draft = Draft.model_validate(DRAFT)

    with pytest.raises(ValidationError, match="frozen"):
        draft.narrative = "Changed."  # type: ignore[misc]
