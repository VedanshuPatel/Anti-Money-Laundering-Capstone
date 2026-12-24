"""The edition check: the procedures in force on the review date, and whether the rule code covers them (plan §5)."""

import datetime as dt

import pytest

from aml_agent.contracts import EditionStatus, PolicyFamily, RecordInvalid
from aml_agent.policy import check_editions, edition_of, parameters_in_force
from tests.unit.policy._config import RULINGS, TABLE, edited, live_policies, policy

NEW_ALERT_EDITION = policy(
    "POL-ALERT-2027",
    "# A later procedure\nPolicy ID: POL-ALERT-2027.\nEffective 2026-07-01 through 2027-12-31.\n\n## 1. Roles\nText.",
)


def _check(review_date, policies=None):
    policies = live_policies() if policies is None else policies
    return check_editions(dt.date.fromisoformat(review_date), "RM-07", policies, TABLE)


# ---------- P-01, P-02: which editions are in force ----------
@pytest.mark.parametrize(
    ("review_date", "policy_ids"),
    [
        pytest.param("2024-02-29", (), id="before-every-procedure"),
        pytest.param("2024-03-01", ("POL-SCREEN-2024",), id="screening-only-first-day"),
        pytest.param("2024-12-31", ("POL-SCREEN-2024",), id="screening-only-last-day"),
        pytest.param("2025-01-01", ("POL-ALERT-2025", "POL-SCREEN-2026"), id="first-in-scope-review"),
        pytest.param("2025-12-31", ("POL-ALERT-2025", "POL-SCREEN-2026"), id="last-review-of-2025"),
        pytest.param("2026-01-01", ("POL-ALERT-2025", "POL-SCREEN-2026"), id="first-review-of-2026"),
        pytest.param("2026-06-30", ("POL-ALERT-2025", "POL-SCREEN-2026"), id="alert-2025-last-day"),
        pytest.param("2026-07-01", ("POL-ALERT-2026", "POL-SCREEN-2026"), id="alert-2026-first-day"),
    ],
)
def test_check_editions_review_date_gives_the_procedures_in_force(review_date, policy_ids):
    assert _check(review_date).policy_ids == policy_ids


def test_check_editions_policy_outside_the_two_families_is_never_a_candidate():
    others = [item for item in live_policies() if not item.policy_id.startswith(("POL-ALERT-", "POL-SCREEN-"))]

    assert _check("2026-08-01", others).policy_ids == ()


def test_check_editions_two_editions_in_force_are_both_reported():
    result = _check("2026-08-01", [*live_policies(), NEW_ALERT_EDITION])

    assert result.policy_ids == ("POL-ALERT-2026", "POL-ALERT-2027", "POL-SCREEN-2026")


@pytest.mark.parametrize("header", ["", "Effective soon.", "Effective 2026-13-01."])
def test_check_editions_unreadable_effective_date_is_refused(header):
    with pytest.raises(RecordInvalid, match="POL-ALERT-2027"):
        _check("2026-08-01", [policy("POL-ALERT-2027", f"# Title\n{header}\n")])


# ---------- known, changed and new ----------
def _status(policies, review_date="2026-08-01"):
    return edition_of(_check(review_date, policies), PolicyFamily.ALERT).status


def test_edition_with_every_quoted_sentence_is_known():
    assert _status(live_policies()) is EditionStatus.KNOWN


def test_edition_with_a_changed_parameter_sentence_is_changed():
    assert _status(edited("POL-ALERT-2026", "at least 80 percent", "at least 70 percent")) is EditionStatus.CHANGED


def test_edition_with_other_spacing_is_known():
    assert _status(edited("POL-ALERT-2026", "at least 80 percent", "at  least\n80 percent")) is EditionStatus.KNOWN


def test_edition_with_other_wording_changed_is_known():
    assert _status(edited("POL-ALERT-2026", "## 8. Case note", "## 8. The case note")) is EditionStatus.KNOWN


def test_edition_not_in_the_settings_table_is_new():
    assert _status([NEW_ALERT_EDITION]) is EditionStatus.NEW


def test_edition_fingerprint_changes_with_the_text():
    before = edition_of(_check("2026-08-01"), PolicyFamily.ALERT)
    after = edition_of(_check("2026-08-01", edited("POL-ALERT-2026", "Roles", "Role")), PolicyFamily.ALERT)

    assert before.text_fingerprint != after.text_fingerprint


def test_edition_of_a_family_with_none_in_force_is_none():
    assert edition_of(_check("2024-06-01"), PolicyFamily.ALERT) is None


# ---------- OP-44: the numbers used before the engine runs ----------
def _numbers(result):
    parameters = parameters_in_force(result, TABLE, RULINGS)
    return parameters and parameters.alert


def test_parameters_of_a_known_edition_are_its_own():
    assert _numbers(_check("2026-06-30")) == TABLE.editions["POL-ALERT-2025"].parameters


def test_parameters_of_a_changed_edition_are_its_reviewed_numbers():
    result = _check("2026-08-01", edited("POL-ALERT-2026", "at least 80 percent", "at least 70 percent"))

    assert _numbers(result).funnel_outflow_min_pct == 80


def test_parameters_of_a_new_edition_are_the_latest_reviewed_ones():
    screening = [item for item in live_policies() if item.policy_id.startswith("POL-SCREEN-")]

    assert (
        _numbers(_check("2026-08-01", [NEW_ALERT_EDITION, *screening])) == TABLE.editions["POL-ALERT-2026"].parameters
    )


def test_parameters_with_two_editions_in_force_come_from_the_highest_id():
    table = TABLE.model_copy(
        update={"editions": {**TABLE.editions, "POL-ALERT-2027": TABLE.editions["POL-ALERT-2025"]}}
    )
    result = _check("2026-08-01", [*live_policies(), NEW_ALERT_EDITION])

    assert parameters_in_force(result, table, RULINGS).alert_rules == "POL-ALERT-2025"


def test_parameters_are_none_when_no_alert_procedure_is_in_force():
    assert parameters_in_force(_check("2024-06-01"), TABLE, RULINGS) is None


def test_policy_reading_rejects_a_date_before_the_first_supported_review_year():
    from aml_agent.policy.editions import policies_in_force

    with pytest.raises(RecordInvalid) as caught:
        policies_in_force(live_policies(), dt.date(2024, 12, 31))

    assert caught.value.fields == ("review_date",)


def test_unknown_alert_edition_is_identified_in_the_case_flags():
    from tests.unit.policy._facts import case, decision

    facts = case()
    editions = _check("2026-08-09", [*live_policies(), NEW_ALERT_EDITION])

    answer = decision(facts.model_copy(update={"editions": editions}))

    assert ("edition_new", NEW_ALERT_EDITION.policy_id) in [(flag.code, flag.subject_id) for flag in answer.flags]


def test_check_editions_honors_configured_in_scope_screening_policy():
    from aml_agent.policy.editions import check_editions

    new_screening = policy("POL-SCREEN-2027", "Effective 2027-01-01.\n## 1. Scope\n")
    result = check_editions(
        dt.date(2026, 8, 9),
        "RM-07",
        [*live_policies(), new_screening],
        TABLE,
        screening_policy="POL-SCREEN-2027",
    )

    assert "POL-SCREEN-2027" in result.policy_ids


def test_policies_in_force_honors_configured_in_scope_screening_policy():
    from aml_agent.policy.editions import policies_in_force

    new_screening = policy("POL-SCREEN-2027", "Effective 2027-01-01.\n## 1. Scope\n")
    active = policies_in_force(
        [*live_policies(), new_screening],
        dt.date(2026, 8, 9),
        screening_policy="POL-SCREEN-2027",
    )

    assert "POL-SCREEN-2027" in active
