"""Draft is the object in docs/OUTPUT_CONTRACT.md and obeys the two fixed limits of ADR 0008."""

import pytest
from pydantic import ValidationError

from aml_agent.contracts import AdverseMedia, Disposition, Draft, ReasonCode, ScreeningResult
from tests.contract._docs import (
    EVALUATOR,
    OUTPUT_CONTRACT_DOC,
    checker_fields,
    output_contract_reason_codes,
    output_contract_values,
)

FIELDS = checker_fields(EVALUATOR.read_text(encoding="utf-8"))
OUTPUT_CONTRACT = OUTPUT_CONTRACT_DOC.read_text(encoding="utf-8")
FOLLOW_UP = {"reason": "round_tripping", "question": "Why did the funds return to the customer within days?"}


def _draft(**overrides):
    fields = {
        "alert_id": "ALR-T001",
        "disposition": "close",
        "reasons": [],
        "policy_ids": ["POL-ALERT-2026", "POL-SCREEN-2026"],
        "flow_path": ["ENT-00001", "ENT-00002"],
        "beneficial_owners": ["ENT-00003"],
        "screening_result": "clear",
        "adverse_media": "none",
        "citations": [{"claim": "The tracing rule.", "source_id": "POL-ALERT-2026", "quote": "follow an outgoing"}],
        "follow_ups": [],
        "narrative": "Recommendation: close.",
    }
    fields.update(overrides)
    return Draft.model_validate(fields)


# ---------- fields and values ----------
def test_draft_fields_are_alert_id_then_checker_fields():
    assert tuple(Draft.model_fields) == ("alert_id", *FIELDS)


def test_draft_json_has_the_output_contract_keys_in_order():
    assert list(_draft().model_dump(mode="json")) == ["alert_id", *FIELDS]


def test_reason_codes_equal_output_contract():
    assert [code.value for code in ReasonCode] == output_contract_reason_codes(OUTPUT_CONTRACT)


def test_dispositions_equal_output_contract():
    assert [value.value for value in Disposition] == output_contract_values(OUTPUT_CONTRACT, "disposition")


def test_screening_results_equal_output_contract():
    assert [value.value for value in ScreeningResult] == output_contract_values(OUTPUT_CONTRACT, "screening_result")


def test_adverse_media_values_equal_output_contract():
    assert [value.value for value in AdverseMedia] == output_contract_values(OUTPUT_CONTRACT, "adverse_media")


def test_draft_rejects_an_unknown_reason_code():
    with pytest.raises(ValidationError):
        _draft(disposition="escalate", reasons=["structuring"], follow_ups=[FOLLOW_UP])


# ---------- the two fixed limits (ADR 0008) ----------
def test_draft_escalation_without_reason_code_is_rejected():
    with pytest.raises(ValidationError, match="escalation needs at least one reason code"):
        _draft(disposition="escalate", reasons=[])


def test_draft_closure_with_reason_code_is_rejected():
    with pytest.raises(ValidationError, match="closure carries no reason code"):
        _draft(disposition="close", reasons=["round_tripping"], follow_ups=[FOLLOW_UP])


def test_draft_escalation_with_reason_code_keeps_it():
    draft = _draft(disposition="escalate", reasons=["round_tripping"], follow_ups=[FOLLOW_UP])

    assert draft.reasons == (ReasonCode.ROUND_TRIPPING,)


def test_draft_closure_without_reason_code_is_accepted():
    assert _draft(disposition="close", reasons=[]).disposition is Disposition.CLOSE


def test_draft_json_writes_reason_codes_as_strings():
    draft = _draft(disposition="escalate", reasons=["round_tripping"], follow_ups=[FOLLOW_UP])

    assert draft.model_dump(mode="json")["reasons"] == ["round_tripping"]
