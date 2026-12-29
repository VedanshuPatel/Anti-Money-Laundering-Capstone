"""The checks on a finished run folder that the deployed tier makes (BP-15). The model here is a stand-in, so this
proves the checks. That the image itself passes them needs Docker and the real models."""

import asyncio
import json
import shutil
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from evals.deployed_run import Outcome, check_run, main, measures

from aml_agent.runtime.config import RunSettings
from evals import build_half
from tests.evals._kit_service import BUILD_HALF, DEV, free_port, kit_service
from tests.evals._silent_model import SilentModel

pytestmark = pytest.mark.slow

DIGEST = "sha256:" + "0a" * 32
CHOSEN = BUILD_HALF[0]
FAKE_KEY = "AKIA" + "A" * 16


def _settings(url) -> RunSettings:
    settings = build_half.settings_for("rehearsal", url, [CHOSEN], workers=1)
    return settings.model_copy(update={"run": settings.run.model_copy(update={"image_digest": DIGEST})})


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    """One chosen alert, worked in a fresh run folder, as for the demo."""
    folder = tmp_path_factory.mktemp("deployed")
    with kit_service(DEV, folder / "service.sqlite", free_port()) as url:
        asyncio.run(build_half.run(_settings(url), live=SilentModel(), runs=folder))
    return SimpleNamespace(folder=folder / "rehearsal", state=folder / "service.sqlite")


@pytest.fixture
def run(finished, tmp_path):
    """A copy, so a test can break it."""
    shutil.copytree(finished.folder, tmp_path / "rehearsal")
    shutil.copy(finished.state, tmp_path / "service.sqlite")
    return SimpleNamespace(folder=tmp_path / "rehearsal", state=tmp_path / "service.sqlite")


def _outcomes(run, **options):
    return {check.name: check.outcome for check in check_run(run.folder, **{"state": run.state, **options})}


def _change(path, statement):
    with closing(sqlite3.connect(path)) as database, database:
        database.execute(statement)


# ---------- a good run ----------
def test_run_with_only_one_chosen_alert_drafts_that_alert_alone(run):
    entries = json.loads((run.folder / "submissions.json").read_text(encoding="utf-8"))

    assert [entry["alert_id"] for entry in entries] == [CHOSEN]


def test_good_run_passes_every_check(run):
    assert set(_outcomes(run, alerts=1).values()) == {Outcome.PASSED}


def test_command_on_a_good_run_succeeds(run):
    assert main([str(run.folder), "--state", str(run.state), "--alerts", "1"]) == 0


# ---------- what makes it fail ----------
def test_run_with_no_image_digest_fails(run):
    _change(run.folder / "journal.sqlite", "UPDATE run SET info = json_remove(info, '$.image_digest')")

    assert _outcomes(run)["image digest"] is Outcome.FAILED


def test_review_that_is_not_pending_fails(run):
    _change(run.state, "UPDATE reviews SET status = 'approved'")

    assert _outcomes(run)["drafts pending"] is Outcome.FAILED


def test_queue_with_fewer_drafts_than_alerts_fails(run):
    assert _outcomes(run, alerts=2)["drafts pending"] is Outcome.FAILED


def test_run_over_the_time_limit_fails(run):
    assert _outcomes(run, minutes=0)["queue time"] is Outcome.FAILED


def test_call_missing_from_the_trace_fails(run):
    (run.folder / "traces" / f"{CHOSEN}.jsonl").write_text("", encoding="utf-8")

    assert _outcomes(run)["audit match"] is Outcome.FAILED


def test_key_in_the_run_folder_fails(run):
    (run.folder / "notes.txt").write_text(FAKE_KEY, encoding="utf-8")

    assert _outcomes(run)["no key in the folder"] is Outcome.FAILED


def test_run_with_no_model_call_fails(run):
    (run.folder / "traces" / f"{CHOSEN}.jsonl").write_text("", encoding="utf-8")

    assert _outcomes(run)["live model calls"] is Outcome.FAILED


# ---------- what can't be checked is never called passed ----------
def test_audit_match_without_the_state_file_is_not_checked(run):
    assert _outcomes(run, state=None)["audit match"] is Outcome.NOT_CHECKED


def test_folder_that_is_not_a_run_is_an_input_error(tmp_path):
    assert main([str(tmp_path)]) == 2


def test_alert_whose_investigation_was_not_finished_fails(run):
    # What an alert ended by the deadline leaves: a pending review, and no saved draft step.
    _change(run.folder / "journal.sqlite", "DELETE FROM steps WHERE step = 'draft'")

    assert _outcomes(run)["alerts finished"] is Outcome.FAILED


def test_run_with_no_confirmed_receipt_fails_the_queue_time(run):
    _change(run.folder / "journal.sqlite", "DELETE FROM marks WHERE mark = 'receipt_confirmed'")

    assert _outcomes(run)["queue time"] is Outcome.FAILED


def test_missing_state_file_is_an_input_error(run):
    assert main([str(run.folder), "--state", str(run.folder / "missing.sqlite")]) == 2


# ---------- the measured inputs of the value case ----------
def _measured(run):
    return [line.split(":")[0] for line in measures(run.folder)]


def test_good_run_measures_time_cost_and_fallback_share(run):
    assert _measured(run) == ["Minutes an alert", "Model cost an alert", "Calls answered by the fallback"]


def test_time_is_not_measured_without_a_confirmed_receipt(run):
    _change(run.folder / "journal.sqlite", "DELETE FROM marks WHERE mark = 'receipt_confirmed'")

    assert _measured(run) == ["Model cost an alert", "Calls answered by the fallback"]


def test_cost_and_fallback_share_are_not_measured_without_a_trace(run):
    (run.folder / "traces" / f"{CHOSEN}.jsonl").unlink()

    assert _measured(run) == ["Minutes an alert"]
