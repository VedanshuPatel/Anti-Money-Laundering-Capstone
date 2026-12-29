"""The gate table, the error analysis by reason code and the value-case inputs (BP-15). No alert is ever named,
because the blind set shares this report and nothing else (docs/test-strategy.md section 6)."""

import json

import pytest
from evals.gate_report import labels_for, submissions_for, write_report

GATES = {"escalation_recall": {"threshold": 0.95, "value": 1.0, "passed": True}}
METRICS = {"false_alarm_closure_rate": 0.8, "escalation_recall": 1.0, "citation_validity": 0.98}
REPORT = {
    "alerts": 2,
    "submitted": 2,
    "gates": GATES,
    "metrics": METRICS,
    "per_reason": {"payee_authority": {"tp": 3, "fp": 1, "fn": 2, "precision": 0.75, "recall": 0.6}},
    "per_alert": [
        {"alert_id": "ALR-X001", "passed": False, "checks": {"flow_path": False, "reasons": True}},
        {"alert_id": "ALR-X002", "passed": True, "checks": {"flow_path": True, "reasons": True}},
    ],
}
LABELS = {"ALR-D001": {}, "ALR-D003": {}}


# ---------- the report ----------
@pytest.mark.parametrize(
    "row",
    [
        "| escalation_recall | 0.95 | 1.0 | PASS |",
        "| payee_authority | 3 | 1 | 2 | 0.75 | 0.6 |",
        "| flow_path | 1 |",
    ],
)
def test_report_has_the_row(row):
    assert row in write_report(REPORT).splitlines()


def test_report_names_no_alert():
    assert "ALR-" not in write_report(REPORT)


def test_report_leaves_out_a_check_that_never_failed():
    assert "| reasons |" not in write_report(REPORT)


def test_closure_rate_is_weighted_to_the_banks_mix():
    # 93% of 2,300 alerts are false alarms, and 80% of those are closed.
    assert "1,711 of 2,300" in write_report(REPORT)


def test_analyst_review_time_is_told_as_not_measured():
    assert "| Review time per drafted alert | Not measured" in write_report(REPORT)


# ---------- one half of dev ----------
def test_labels_of_one_half_leave_out_the_other():
    assert list(labels_for(LABELS, "checkpoint")) == ["ALR-D003"]


def test_labels_with_no_half_named_are_all_kept():
    assert labels_for(LABELS, None) == LABELS


def test_submissions_are_kept_only_for_labelled_alerts(tmp_path):
    path = tmp_path / "submissions.json"
    path.write_text(json.dumps([{"alert_id": "ALR-D001"}, {"alert_id": "ALR-D003"}]), encoding="utf-8")

    assert submissions_for(path, {"ALR-D003": {}}) == [{"alert_id": "ALR-D003"}]


def test_submissions_of_a_whole_run_keep_an_unknown_alert(tmp_path):
    path = tmp_path / "submissions.json"
    path.write_text(json.dumps([{"alert_id": "ALR-X999"}]), encoding="utf-8")

    assert submissions_for(path, None) == [{"alert_id": "ALR-X999"}]
