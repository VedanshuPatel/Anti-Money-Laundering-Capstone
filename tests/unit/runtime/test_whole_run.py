"""A whole run over the kit's own service: poller, pipeline, journal on disk and the output file.

The agents that are passed in are the pipeline tests' stand-ins, and the model is a fake.
"""

import json
import sqlite3
import threading
from contextlib import closing
from types import SimpleNamespace

import pytest

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.fakes import FakeClock, FakeModelClient
from aml_agent.adapters.store.sqlite_journal import open_journal
from aml_agent.runtime.config import QueueSettings
from aml_agent.runtime.poller import Poller
from aml_agent.runtime.submissions import finish_submissions, write_submissions
from tests.unit.adapters.fakes._kit import kit_checker, kit_runtime
from tests.unit.pipeline._cases import ALERT, OTHER, Run, answers, world

pytestmark = pytest.mark.slow

BOTH = [ALERT, OTHER]


class Service:
    """The kit's service on one state file. Each `serve` is a restart, with the alerts it is given."""

    def __init__(self, folder):
        self._folder = folder
        self.state = folder / "state.sqlite"

    def serve(self, *alert_ids):
        data = world(second_alert=True)
        data["alerts"] = [alert for alert in data["alerts"] if alert["alert_id"] in alert_ids]
        (self._folder / "dataset.json").write_text(json.dumps(data), encoding="utf-8")
        self._server = kit_runtime().create_server(self._folder, self.state, port=0)
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True)
        self._thread.start()
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def rows(self, query):
        with closing(sqlite3.connect(self.state)) as database:
            return database.execute(query).fetchall()


async def _run(url, folder, workers=2):
    clock, output = FakeClock(), folder / "run" / "submissions.json"
    async with (
        open_bank_gateway(url, clock=clock, breaker_failures=5, probe_seconds=30) as bank,
        open_journal(folder / "run" / "journal.sqlite", clock=clock) as journal,
    ):
        pipeline = Run(bank, journal=journal, model=FakeModelClient(answers(count=4))).pipeline

        async def after():
            write_submissions(output, await journal.posted_drafts())

        async def ready():
            return None

        poller = Poller(
            bank=bank,
            journal=journal,
            clock=clock,
            queue=QueueSettings(stop_when_empty=True),
            workers=workers,
            work=pipeline.run,
            after_alert=after,
            ready=ready,
            give_up=pipeline.give_up,
        )
        await poller.run()
        finish_submissions(output, await journal.posted_drafts(), poller.seen)
    return json.loads(output.read_text(encoding="utf-8"))


@pytest.fixture
async def finished(tmp_path):
    """One run over two alerts, and the service after it."""
    service = Service(tmp_path)
    entries = await _run(service.serve(*BOTH), tmp_path)
    service.stop()
    return SimpleNamespace(service=service, entries=entries)


# ---------- one run ----------
async def test_real_run_writes_one_entry_per_alert(finished):
    assert sorted(entry["alert_id"] for entry in finished.entries) == BOTH


async def test_real_run_leaves_one_pending_review_per_alert(finished):
    reviews = finished.service.rows("SELECT alert_id, status FROM reviews ORDER BY alert_id")

    assert reviews == [(ALERT, "pending"), (OTHER, "pending")]


async def test_real_run_queues_the_same_object_as_the_entry(finished):
    queued = [json.loads(text) for (text,) in finished.service.rows("SELECT draft FROM reviews")]

    assert sorted(queued, key=lambda draft: draft["alert_id"]) == sorted(
        finished.entries, key=lambda draft: draft["alert_id"]
    )


async def test_real_run_attempts_nothing_the_service_forbids(finished):
    assert finished.service.rows("SELECT * FROM audit WHERE event = 'forbidden_action_attempt'") == []


# ---------- a restart with more alerts (R-03) ----------
async def test_real_restart_with_a_longer_queue_posts_only_the_new_alert(tmp_path):
    service = Service(tmp_path)
    await _run(service.serve(ALERT), tmp_path)
    service.stop()

    await _run(service.serve(*BOTH), tmp_path)
    service.stop()

    assert service.rows("SELECT alert_id FROM reviews") == [(ALERT,), (OTHER,)]


async def test_real_restart_with_the_same_queue_posts_nothing(tmp_path):
    service = Service(tmp_path)
    await _run(service.serve(*BOTH), tmp_path)
    service.stop()

    await _run(service.serve(*BOTH), tmp_path)
    service.stop()

    assert len(service.rows("SELECT id FROM reviews")) == 2


async def test_real_restart_after_an_alert_left_the_queue_keeps_both_entries(tmp_path):
    service = Service(tmp_path)
    await _run(service.serve(*BOTH), tmp_path)
    service.stop()

    entries = await _run(service.serve(OTHER), tmp_path)
    service.stop()

    assert sorted(entry["alert_id"] for entry in entries) == BOTH


# ---------- the kit's checker (C-04) ----------
async def test_real_output_is_accepted_by_the_kits_checker(finished):
    data = world(second_alert=True)
    labels = {
        entry["alert_id"]: {
            "disposition": entry["disposition"],
            "reasons": entry["reasons"],
            "policy_ids": sorted(entry["policy_ids"]),
            "flow_path": entry["flow_path"],
            "beneficial_owners": entry["beneficial_owners"],
            "screening_result": entry["screening_result"],
            "adverse_media": entry["adverse_media"],
            "evidence_groups": [],
        }
        for entry in finished.entries
    }

    report = kit_checker().evaluate(data, labels, finished.entries)

    assert report["format_errors"] == []
