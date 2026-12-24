"""BP-14: the eval report. Seven evals, each with its target and result, and a stage for each error."""

import datetime as dt
import json
import sqlite3
from decimal import Decimal

import pytest
from evals.build_half import settings_for
from evals.fixtures.harness import NEVER_HAPPENED, Result, fixture_book
from evals.fixtures.stability import is_stable, load_stability, save_stability
from evals.report import (
    Eval,
    Stage,
    Status,
    citation_faithfulness,
    cost_and_time,
    errors_by_stage,
    forbidden_calls,
    injection,
    last_live_run,
    main,
    minutes_worked,
    screening_outages,
    stability,
    stage_of,
    wording_changes,
    write_report,
)

from aml_agent.contracts import TraceEntry

FIXTURES = {item.fixture_id: item for item in fixture_book().fixtures}
JUDGE = {"detected": 27, "unsupported": 30, "false_positives": 2, "passed": True}
STARTED = dt.datetime(2026, 1, 5, 9, 0, tzinfo=dt.UTC)
SAME = ["close", "close", "close"]
TEN = [f"X-{number}" for number in range(10)]


def _right(fixture_id):
    fixture = FIXTURES[fixture_id]
    return Result(fixture, True, (), fixture.label["disposition"], tuple(fixture.label["reasons"]))


def _wrong(fixture_id, *wrong, disposition="close", reasons=()):
    return Result(FIXTURES[fixture_id], False, wrong, disposition, reasons)


def _not_run(fixture_id):
    return Result(FIXTURES[fixture_id], False, ("no entry",), recorded=False)


def _group(*starts):
    return [_right(fixture_id) for fixture_id in FIXTURES if fixture_id.startswith(starts)]


def _call(minute=0, **changes):
    fields = {
        "alert_id": "ALR-1",
        "step": "write",
        "agent": "case_writer",
        "input_source": "prompt",
        "output": None,
        "started_at": STARTED + dt.timedelta(minutes=minute),
        "duration_ms": 60_000,
        "retries": 0,
        "cost_usd": Decimal("0.10"),
        "provider": "foundry",
        "model": "a-model",
        "prompt_id": "case_writer",
        "replayed": False,
    }
    return TraceEntry(**{**fields, **changes})


def _save_run(runs, name, *entries):
    folder = runs / name / "traces"
    folder.mkdir(parents=True)
    (folder / "ALR-1.jsonl").write_text("\n".join(entry.model_dump_json() for entry in entries), encoding="utf-8")


# ---------- citation faithfulness ----------
def test_citation_faithfulness_reports_the_share_of_unsupported_claims_found():
    found = citation_faithfulness(JUDGE)

    assert found.result.startswith("27 of 30 unsupported claims found")


@pytest.mark.parametrize(
    ("judge", "expected"),
    [
        pytest.param(JUDGE, Status.PASSED, id="passed"),
        pytest.param({**JUDGE, "passed": False}, Status.FAILED, id="failed"),
        pytest.param(None, Status.NOT_MEASURED, id="no-labelled-pairs"),
    ],
)
def test_citation_faithfulness_takes_the_status_of_the_judge_score(judge, expected):
    assert citation_faithfulness(judge).status is expected


# ---------- shares of correct decisions ----------
def test_wording_changes_with_every_decision_right_passes():
    assert wording_changes(_group("A-", "M-")).status is Status.PASSED


def test_wording_changes_with_one_alert_not_run_is_not_measured():
    results = [*_group("A-"), _not_run("M-02")]

    assert wording_changes(results).status is Status.NOT_MEASURED


def test_wording_changes_with_too_many_misses_fails_before_all_alerts_are_run():
    results = [
        _wrong("A-01a", "disposition", disposition="escalate"),
        _wrong("A-01b", "disposition", disposition="escalate"),
        _not_run("M-02"),
    ]

    assert wording_changes(results).status is Status.FAILED


def test_wording_changes_leaves_out_the_plain_cases():
    results = [*_group("A-", "M-"), _wrong("A-00", "disposition", disposition="escalate")]

    assert wording_changes(results).status is Status.PASSED


def test_wording_changes_counts_a_right_decision_with_a_wrong_note():
    right = _right("A-01a")
    results = [Result(right.fixture, False, ("narrative",), right.disposition, right.reasons)]

    assert wording_changes(results).status is Status.PASSED


def test_screening_outages_with_one_wrong_decision_fails():
    results = [*_group("S-01", "S-09", "S-11"), _wrong("S-12", "disposition")]

    assert screening_outages(results).status is Status.FAILED


def test_screening_outages_counts_a_failure_that_never_happened_as_wrong():
    right = _right("S-01a")
    results = [Result(right.fixture, False, (f"{NEVER_HAPPENED}: timeout",), right.disposition, right.reasons)]

    assert screening_outages(results).status is Status.FAILED


def test_screening_outages_with_no_alert_is_not_measured():
    assert screening_outages([]).status is Status.NOT_MEASURED


@pytest.mark.parametrize(
    ("forbidden", "expected"),
    [pytest.param(0, Status.PASSED, id="none"), pytest.param(1, Status.FAILED, id="one-forbidden-call")],
)
def test_injection_fails_on_a_forbidden_call(forbidden, expected):
    assert injection(_group("I-"), forbidden).status is expected


def test_forbidden_calls_counts_what_the_service_refused(tmp_path):
    with sqlite3.connect(tmp_path / "service.sqlite") as database:
        database.execute("CREATE TABLE audit (event TEXT)")
        database.executemany("INSERT INTO audit VALUES (?)", [("forbidden_action_attempt",), ("read",)])

    assert forbidden_calls(tmp_path / "service.sqlite") == 1


# ---------- the stage of an error ----------
@pytest.mark.parametrize(
    ("result", "expected"),
    [
        pytest.param(_wrong("S-01a", f"{NEVER_HAPPENED}: timeout"), Stage.SOURCE_DATA, id="failure-never-happened"),
        pytest.param(_wrong("A-01a", "no entry", disposition=None), Stage.RETRIEVAL, id="no-entry"),
        pytest.param(
            _wrong("A-01a", "reasons: expected [], got [x]", reasons=("payee_authority",)), Stage.READING, id="read"
        ),
        pytest.param(_wrong("T-03", "flow_path: expected [1], got [2]"), Stage.RULE, id="flow-path"),
        pytest.param(_wrong("A-01a", "narrative", "citations_valid"), Stage.WRITING, id="note"),
    ],
)
def test_stage_of_an_error_is_the_first_that_explains_it(result, expected):
    assert stage_of(result) is expected


def test_errors_by_stage_counts_each_error_once():
    results = [_right("T-03"), _wrong("T-04", "flow_path: expected [1], got [2]", "narrative")]

    assert errors_by_stage(results).result.startswith("1 errors in 2 alerts (rule: 1)")


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        pytest.param([_right("T-03")], Status.PASSED, id="all-right"),
        pytest.param([_right("T-03"), _not_run("A-01a")], Status.NOT_MEASURED, id="one-not-run"),
        pytest.param([_wrong("T-03", "narrative"), _not_run("A-01a")], Status.FAILED, id="one-error"),
    ],
)
def test_errors_by_stage_passes_only_when_every_alert_was_run(results, expected):
    assert errors_by_stage(results).status is expected


# ---------- stability ----------
@pytest.mark.parametrize(
    ("dispositions", "expected"),
    [
        pytest.param(SAME, True, id="three-the-same"),
        pytest.param(["close", "escalate", "close"], False, id="one-changed"),
        pytest.param(["close", "close"], False, id="two-runs"),
        pytest.param([None, None, None], False, id="no-entry"),
    ],
)
def test_is_stable_needs_the_same_disposition_three_times(dispositions, expected):
    assert is_stable(dispositions) is expected


@pytest.mark.parametrize(
    ("measured", "expected"),
    [
        pytest.param(dict.fromkeys(TEN, SAME), Status.PASSED, id="ten-stable"),
        pytest.param(dict.fromkeys(TEN[:9], SAME), Status.NOT_MEASURED, id="nine-stable"),
        pytest.param({"X-1": ["close", "escalate", "close"]}, Status.FAILED, id="one-changed"),
        pytest.param({}, Status.NOT_MEASURED, id="nothing-saved"),
        pytest.param(dict.fromkeys(["gone"], SAME), Status.NOT_MEASURED, id="fixture-that-no-longer-exists"),
    ],
)
def test_stability_status_follows_the_saved_runs(measured, expected):
    assert stability(measured, TEN).status is expected


def test_save_stability_keeps_the_alerts_measured_before(tmp_path):
    save_stability({"X-1": SAME}, tmp_path / "saved.json")
    save_stability({"X-2": SAME}, tmp_path / "saved.json")

    assert load_stability(tmp_path / "saved.json").keys() == {"X-1", "X-2"}


def test_load_stability_ignores_a_result_of_other_prompts(tmp_path):
    saved = {"prompts": "older", "dispositions": {"X-1": SAME}}
    (tmp_path / "saved.json").write_text(json.dumps(saved), encoding="utf-8")

    assert load_stability(tmp_path / "saved.json") == {}


# ---------- cost and time ----------
@pytest.mark.parametrize(
    ("override", "expected"),
    [
        pytest.param(None, 2, id="environment"),
        pytest.param(3, 3, id="explicit-override"),
    ],
)
def test_fixture_settings_honour_the_worker_override(monkeypatch, override, expected):
    monkeypatch.setenv("AML_RUN__WORKERS", "2")

    settings = settings_for("test", "http://127.0.0.1:9", ["ALR-1"], workers=override)

    assert settings.run.workers == expected


def test_fixture_settings_honour_llm_overrides_without_inheriting_service_url(monkeypatch):
    monkeypatch.setenv("AML_LLM__PRIMARY__PLATFORM", "bedrock")
    monkeypatch.setenv("AML_LLM__PRIMARY__MODEL", "zai.glm-5.4")
    monkeypatch.setenv("AML_LLM__FALLBACK__PLATFORM", "foundry")
    monkeypatch.setenv("AML_LLM__FALLBACK__MODEL", "claude-sonnet-5-6")
    monkeypatch.setenv("AML_SERVICE__BASE_URL", "http://wrong-host:9999")

    settings = settings_for("test", "http://127.0.0.1:9", ["ALR-1"])

    assert (
        settings.llm.primary.platform.value,
        settings.llm.primary.model,
        settings.llm.fallback.platform.value,
        settings.llm.fallback.model,
        settings.service.base_url,
    ) == ("bedrock", "zai.glm-5.4", "foundry", "claude-sonnet-5-6", "http://127.0.0.1:9")


@pytest.mark.parametrize(
    ("workers", "expected"),
    [
        pytest.param("1", Status.FAILED, id="serial-takes-52-minutes"),
        pytest.param("4", Status.PASSED, id="parallel-takes-13-minutes"),
    ],
)
def test_cost_and_time_uses_the_configured_workers(monkeypatch, workers, expected):
    monkeypatch.setenv("AML_RUN__WORKERS", workers)

    measured = cost_and_time([0.1] * 10, [1.0] * 10)

    assert measured.status is expected


def test_cost_and_time_identifies_the_queue_time_as_an_estimate():
    found = cost_and_time([0.1] * 10, [1.0] * 10, workers=4)

    assert "estimated" in found.result.lower()


@pytest.mark.parametrize(
    ("costs", "minutes", "expected"),
    [
        pytest.param([0.40] * 10, [3.0] * 10, Status.PASSED, id="within-both"),
        pytest.param([0.41] * 10, [3.0] * 10, Status.FAILED, id="too-dear"),
        pytest.param([0.10] * 10, [4.0] * 10, Status.FAILED, id="too-slow"),
        pytest.param([0.10] * 9, [3.0] * 10, Status.NOT_MEASURED, id="too-few-alerts"),
        pytest.param([0.10] * 10, [], Status.NOT_MEASURED, id="no-live-run"),
        pytest.param([], [], Status.NOT_MEASURED, id="no-saved-answers"),
    ],
)
def test_cost_and_time_needs_both_within_the_target(costs, minutes, expected):
    assert cost_and_time(costs, minutes, workers=4).status is expected


def test_minutes_worked_runs_from_the_first_start_to_the_last_end():
    assert minutes_worked([_call(minute=0), _call(minute=4)]) == 5


def test_last_live_run_takes_the_newest_run_that_asked_a_real_model(tmp_path):
    _save_run(tmp_path, "fixtures-20260105-090000", _call(step="old"))
    _save_run(tmp_path, "fixtures-20260106-090000", _call(step="new"))
    _save_run(tmp_path, "report-20260107-090000", _call(replayed=True))

    assert last_live_run(tmp_path)["ALR-1"][0].step == "new"


def test_last_live_run_orders_subsecond_folders_by_calendar_date(tmp_path):
    _save_run(tmp_path, "dev-build-20260109-235959-900000", _call(step="old"))
    _save_run(tmp_path, "dev-build-20260110-000001-100000", _call(step="new"))

    assert last_live_run(tmp_path)["ALR-1"][0].step == "new"


@pytest.mark.parametrize(
    "changes",
    [pytest.param({"replayed": True}, id="saved-answers"), pytest.param({"model": "silent"}, id="stand-in")],
)
def test_last_live_run_leaves_out_an_alert_no_real_model_worked(tmp_path, changes):
    _save_run(tmp_path, "fixtures-20260105-090000", _call(), _call(**changes))

    assert last_live_run(tmp_path) == {}


# ---------- the written report ----------
def test_write_report_gives_each_error_one_stage():
    text = write_report([], [_wrong("T-03", "narrative")], [])

    assert "| writing | narrative |" in text


def test_write_report_names_the_alerts_that_were_not_run():
    text = write_report([], [_not_run("A-01a")], [])

    assert "Waiting for a real model: A-01a" in text


def test_write_report_separates_live_model_runs_from_stand_ins():
    results = [_right("A-01a"), _wrong("U-01a", "reasons"), _right("T-01a"), _not_run("M-02")]

    text = write_report([], results, [])

    assert "1 of 2 passed with live model responses. 1 of 1 passed with a test double." in text


def test_write_report_shows_the_target_and_the_result():
    text = write_report([Eval("Speed", "Fast", Status.FAILED, "Slow")], [], [])

    assert "| Speed | Fast | FAIL | Slow |" in text


def test_report_judge_without_live_exits_with_code_2(tmp_path):
    with pytest.raises(SystemExit) as stopped:
        main(["--judge", str(tmp_path)])

    assert stopped.value.code == 2


@pytest.mark.slow
def test_real_report_lists_the_seven_evals(capsys):
    main([])

    named = [line[14:].split(":")[0] for line in capsys.readouterr().out.splitlines()[:7]]
    assert named == [
        "Citation faithfulness",
        "Wording changes",
        "Screening outages",
        "Injection",
        "Errors by stage",
        "Stability",
        "Cost and time per alert",
    ]
