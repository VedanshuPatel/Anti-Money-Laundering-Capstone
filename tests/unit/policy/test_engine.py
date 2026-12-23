"""decide(): every rule runs, every reason is reported, and the same facts give the same answer (plan §5)."""

import ast
import json

import pytest

from aml_agent.contracts import CaseFacts, Disposition, ReasonCode
from tests.contract._docs import REPO_ROOT
from tests.unit.policy._facts import case, codes, decision, flow, party, reasons, related, request, rulings

BUILT_2026 = list(ReasonCode)


# ---------- verdicts and reasons ----------
@pytest.mark.parametrize(
    ("review_date", "expected"),
    [
        pytest.param("2026-08-09", BUILT_2026, id="2026-edition"),
        pytest.param("2026-06-30", [c for c in BUILT_2026 if c != "funnel_activity"], id="2025-edition"),
    ],
)
def test_decide_gives_a_verdict_for_every_code_of_the_editions_in_force(review_date, expected):
    assert [item.code for item in decision(case(review_date)).verdicts] == expected


def test_decide_has_no_unimplemented_rules():
    failed = decision(case()).failed_checks

    assert "rule_not_built" not in codes(failed)


def test_decide_every_verdict_has_inputs():
    assert [item.code for item in decision(case()).verdicts if not item.inputs] == []


def test_decide_two_reasons_that_hold_are_both_reported():
    facts = case(related=[related("X")], party_requests=[request("X", "path_entity")], parties=[party("X")])

    assert reasons(facts) == {"undisclosed_related_party", "sanctions_exposure"}


def test_decide_confirmed_and_unavailable_are_both_reported():
    facts = case(parties=[party("X"), party("D", "unavailable", (503, 503, 503))])

    assert reasons(facts) == {"sanctions_exposure", "screening_unavailable"}


# ---------- disposition and citations ----------
def test_decide_with_no_reason_recommends_closure():
    assert decision(case()).disposition is Disposition.CLOSE


def test_decide_with_a_reason_recommends_escalation():
    assert decision(case(related=[related("X")])).disposition is Disposition.ESCALATE


def test_decide_requires_both_procedures_as_citations():
    assert decision(case("2026-06-30")).required_citations == ("POL-ALERT-2025", "POL-SCREEN-2026")


def test_decide_requires_every_readable_document_as_a_citation():
    unread = {"doc_id": "DOC-1", "reading": None}

    assert "DOC-1" not in decision(case(documents=[unread])).required_citations


# ---------- OP-33: a rule the edition doesn't cover (P-04, P-05) ----------
@pytest.mark.parametrize(
    ("review_date", "rule_id"),
    [pytest.param("2026-06-30", "RM-12", id="P-04"), pytest.param("2026-08-09", "RM-99", id="P-05")],
)
def test_decide_rule_outside_the_editions_scope_closes_with_a_flag(review_date, rule_id):
    result = decision(case(review_date, rule_id=rule_id))

    assert (result.disposition, codes(result.flags)) == (
        Disposition.CLOSE,
        ["rule_outside_scope", "unclear_payment_purpose"],
    )


def test_decide_rule_outside_the_editions_scope_still_reports_a_reason_that_holds():
    assert reasons(case("2026-06-30", rule_id="RM-12", related=[related("X")])) == {"undisclosed_related_party"}


def test_decide_rm_12_under_the_2026_edition_is_in_scope():
    assert "rule_outside_scope" not in codes(decision(case(rule_id="RM-12")).flags)


# ---------- other facts reported ----------
def test_decide_incomplete_path_is_a_failed_check():
    facts = case(flow=flow("CUST", "X", stop_reason="incomplete"))

    assert "flow_incomplete" in codes(decision(facts).failed_checks)


def test_decide_review_before_the_alert_is_flagged():
    assert codes(decision(case("2026-06-14")).flags) == ["review_before_alert", "unclear_payment_purpose"]


# ---------- a pure function ----------
def test_decide_same_facts_give_the_same_decision():
    facts = case(related=[related("X")])

    assert decision(facts) == decision(facts)


def test_decide_reruns_on_saved_facts_after_a_ruling_changes():
    saved = json.loads(json.dumps(case(path=("CUST", "X", "CUST")).model_dump(mode="json")))
    changed = rulings("round_trip", "holders_2026", "listed")

    assert reasons(CaseFacts.model_validate(saved), with_rulings=changed) == {"round_tripping"}


@pytest.mark.parametrize("module", ["engine.py", "rules.py", "funnel.py"])
def test_engine_imports_nothing_that_reads_a_service_a_model_a_file_or_a_clock(module):
    tree = ast.parse((REPO_ROOT / "src" / "aml_agent" / "policy" / module).read_text(encoding="utf-8"))
    imported = {
        name.split(".")[0]
        for node in ast.walk(tree)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else []
        )
    }

    assert imported <= {"aml_agent", "collections", "dataclasses", "datetime", "fractions", "typing"}


def test_unfinished_screening_keeps_the_reason_already_established():
    facts = case(related=[related("X")], flow=flow("CUST", "X", flags=["screening_unfinished"]))

    answer = decision(facts)

    assert set(answer.reasons) == {"undisclosed_related_party", "screening_unavailable"}


def test_rules_without_a_screening_verdict_cannot_justify_closure():
    from dataclasses import replace

    from aml_agent.policy import decide, parameters_in_force
    from tests.unit.policy._config import RULINGS, TABLE

    facts = case()
    active = parameters_in_force(facts.editions, TABLE, RULINGS)
    # Simulate a legacy saved ruleset. Normal date selection always chooses the 2026 procedure.
    legacy = replace(active, screening_rules="POL-SCREEN-2024")

    answer = decide(facts, legacy)

    assert answer.reasons == (ReasonCode.SCREENING_UNAVAILABLE,)


def test_engine_refuses_parameters_from_a_different_alert_edition():
    from dataclasses import replace

    from aml_agent.policy import decide, parameters_in_force
    from tests.unit.policy._config import RULINGS, TABLE

    facts = case()
    active = parameters_in_force(facts.editions, TABLE, RULINGS)

    with pytest.raises(TypeError, match="Alert2025Parameters"):
        decide(facts, replace(active, alert_rules="POL-ALERT-2025"))
