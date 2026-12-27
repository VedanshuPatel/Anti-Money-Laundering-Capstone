"""A run on ten dev alerts: every call the service saw is in our trace, and the page shows the run (BP-13)."""

import asyncio
from decimal import Decimal
from types import SimpleNamespace

import pytest

from aml_agent.adapters.store.jsonl_trace import JsonlTraceSink
from aml_agent.pipeline.masking import NO_BANK_DATA
from evals import audit_match, build_half
from tests.evals._kit_service import BUILD_HALF, DEV, free_port, kit_service
from tests.evals._silent_model import SilentModel

pytestmark = pytest.mark.slow

TEN = BUILD_HALF[:10]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("operations")
    with kit_service(DEV, folder / "service.sqlite", free_port()) as url:
        settings = build_half.settings_for("dev", url, TEN, workers=2)
        asyncio.run(build_half.run(settings, live=SilentModel(), runs=folder))
    return SimpleNamespace(folder=folder / "dev", state=folder / "service.sqlite")


# ---------- the audit match ----------
def test_real_run_has_every_call_the_service_saw_in_its_trace(run):
    found = audit_match.compare(run.folder, run.state)

    assert (found.unmatched, found.forbidden, found.paired > 300) == ((), (), True)


def test_real_audit_row_is_reported_when_its_trace_entry_is_gone(run, tmp_path):
    folder = tmp_path / "traces"
    folder.mkdir()
    for path in (run.folder / "traces").iterdir():
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [line for line in lines if not (path.stem == TEN[0] and '"get_kyc ' in line)]
        (folder / path.name).write_text("".join(kept), encoding="utf-8")

    found = audit_match.compare(tmp_path, run.state)

    assert [(row.alert_id, row.client) for row in found.unmatched] == [(TEN[0], "ownership")]


def test_real_audit_match_command_succeeds_on_the_run(run, capsys):
    code = audit_match.main([str(run.folder), "--state", str(run.state)])

    assert (code, "0 with no trace entry" in capsys.readouterr().out) == (0, True)


def test_audit_match_command_with_no_state_file_fails_and_creates_none(run, tmp_path):
    missing = tmp_path / "missing.sqlite"

    code = audit_match.main([str(run.folder), "--state", str(missing)])

    assert (code, missing.exists()) == (2, False)


# ---------- the page ----------
def test_real_run_leaves_a_page_that_shows_every_alert_finished(run):
    page = (run.folder / "operations.html").read_text(encoding="utf-8")

    assert "10 of 10" in page


def test_real_run_gives_each_model_call_a_cost(run):
    calls = [entry for entry in JsonlTraceSink(run.folder / "traces").entries(TEN[0]) if entry.prompt_id]

    # One token each way at the primary's price: USD 2 and USD 10 per million.
    assert {entry.cost_usd for entry in calls} == {Decimal("0.000012")}


def test_real_run_traces_the_masked_text_of_every_model_call(run):
    entries = [entry for alert_id in TEN for entry in JsonlTraceSink(run.folder / "traces").entries(alert_id)]
    calls = [entry for entry in entries if entry.prompt_id and entry.prompt_id not in NO_BANK_DATA]
    names = {
        alert_id: next(e.output["legal_name"]["text"] for e in entries if e.alert_id == alert_id and _is_kyc(e))
        for alert_id in TEN
    }

    leaks = [call.prompt_id for call in calls for block in call.sent if names[call.alert_id] in block.content.text]

    assert (len(calls) > 50, leaks) == (True, [])


def _is_kyc(entry):
    return entry.input_source.startswith("get_kyc") and entry.output is not None


def test_real_run_leaves_a_page_for_every_trace_and_every_submission(run):
    pages = [(run.folder / name).read_text(encoding="utf-8") for name in ("trace.html", "submissions.html")]

    assert [[alert_id for alert_id in TEN if alert_id not in page] for page in pages] == [[], []]
