"""The gate table, the error analysis by reason code and the value-case inputs (BP-15). No alert is ever named,
because the blind set shares this report and nothing else (docs/test-strategy.md section 6)."""

import json

import pytest
from evals.gate_report import labels_for, main, submissions_for, write_report

from tests.evals._kit_service import BUILD_HALF, DEV, dev_labels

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


# ---------- the command, with the kit's own checker ----------
ONE, TWO = BUILD_HALF[:2]


@pytest.fixture
def score(tmp_path):
    """Score a run that holds these submissions."""
    labels = tmp_path / "all-labels.json"
    labels.write_text(json.dumps({alert_id: dev_labels()[alert_id] for alert_id in (ONE, TWO)}), encoding="utf-8")
    (tmp_path / "rehearsal").mkdir()

    def command(submissions, *options, data=DEV):
        (tmp_path / "rehearsal" / "submissions.json").write_text(json.dumps(submissions), encoding="utf-8")
        return main([str(tmp_path / "rehearsal"), "--data", str(data), "--labels", str(labels), *options])

    return command


def test_command_on_a_run_that_misses_a_gate_fails_and_still_writes_the_report(score, tmp_path):
    code = score([{"alert_id": ONE}])

    report = (tmp_path / "rehearsal-gates-all" / "gate-report.md").read_text(encoding="utf-8")
    assert (code, "1 of 2 alerts have a draft." in report) == (1, True)


def test_command_leaves_nothing_in_the_run_folder(score, tmp_path):
    score([{"alert_id": ONE}])

    assert [path.name for path in (tmp_path / "rehearsal").iterdir()] == ["submissions.json"]


def test_command_on_one_half_scores_that_half_alone(score, tmp_path):
    score([{"alert_id": ONE}, {"alert_id": "ALR-X999"}], "--half", "build")

    scored = json.loads((tmp_path / "rehearsal-gates-build" / "submissions.json").read_text(encoding="utf-8"))
    assert scored == [{"alert_id": ONE}]


def test_command_on_a_run_without_submissions_is_an_input_error(tmp_path):
    labels = tmp_path / "all-labels.json"
    labels.write_text("{}", encoding="utf-8")

    assert main([str(tmp_path / "missing"), "--data", str(DEV), "--labels", str(labels)]) == 2


def test_command_on_submissions_the_checker_cannot_read_writes_no_report(score, tmp_path):
    code = score({"alert_id": ONE})

    assert (code, (tmp_path / "rehearsal-gates-all" / "gate-report.md").exists()) == (2, False)


def test_command_never_shows_an_earlier_score_when_the_checker_stops(score, tmp_path, capsys):
    score([{"alert_id": ONE}])
    capsys.readouterr()

    code = score([{"alert_id": ONE}], data=tmp_path / "no-dataset")

    assert (code, capsys.readouterr().out) == (2, "")
