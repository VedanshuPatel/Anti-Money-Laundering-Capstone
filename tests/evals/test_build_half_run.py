"""The code of `aml-agent run` on ten dev alerts, scored by the kit's unmodified checker.

The model states nothing, so this proves the run and its output, not the gates. The gates need recordings of a real
model: `python -m evals.build_half`.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from evals import build_half
from tests.evals._kit_service import BUILD_HALF, DEV, dev_labels, free_port, kit_service
from tests.evals._silent_model import SilentModel
from tests.unit.adapters.fakes._kit import kit_checker

pytestmark = pytest.mark.slow

TEN = BUILD_HALF[:10]


async def _run(name, folder, live):
    """One run on a fresh service. Returns the entries by alert."""
    with kit_service(DEV, folder / f"{name}.sqlite", free_port()) as url:
        settings = build_half.settings_for(name, url, TEN, workers=2)
        await build_half.run(settings, live=live, recordings=folder / "recordings", runs=folder)
    entries = json.loads((folder / name / "submissions.json").read_text(encoding="utf-8"))
    return {entry["alert_id"]: entry for entry in entries}


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """A run that asks the model, and one that only replays what the first recorded."""
    folder = tmp_path_factory.mktemp("build-half")
    recorded = asyncio.run(_run("recorded", folder, SilentModel()))
    replayed = asyncio.run(_run("replayed", folder, None))
    return SimpleNamespace(recorded=recorded, replayed=replayed, folder=folder)


def test_real_run_on_ten_dev_alerts_is_accepted_by_the_checker(runs):
    data = json.loads((DEV / "dataset.json").read_text(encoding="utf-8"))
    labels = {alert_id: dev_labels()[alert_id] for alert_id in TEN}

    report = kit_checker().evaluate(data, labels, list(runs.recorded.values()))

    assert (report["format_errors"], report["submitted"]) == ([], 10)


def test_real_run_replayed_on_a_new_service_gives_the_same_entries(runs):
    assert runs.replayed == runs.recorded


def test_real_run_replays_a_narrative_review_for_every_alert(runs):
    traces = (runs.folder / "replayed" / "traces").glob("*.jsonl")

    reviewed = {
        entry["alert_id"]
        for path in traces
        for entry in map(json.loads, path.read_text(encoding="utf-8").splitlines())
        if entry["prompt_id"] == "narrative_support" and entry["replayed"] is True
    }

    assert reviewed == set(TEN)


def test_real_run_keeps_one_trace_file_per_alert(runs):
    traces = {path.stem for path in (runs.folder / "recorded" / "traces").iterdir()}

    assert traces - {"none"} == set(TEN)
