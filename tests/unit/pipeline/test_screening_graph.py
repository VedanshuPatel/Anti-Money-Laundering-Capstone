"""Graph evidence saved alongside the verdict inputs, inspected through the journal."""

import asyncio

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryJournal
from aml_agent.adapters.store.sqlite_journal import open_journal
from aml_agent.contracts import ModelUnavailable, Step
from tests.unit.pipeline._cases import ALERT, Run, Stopped, StoppingJournal, answers, world


def _edges(snapshot, kind):
    return [edge for edge in snapshot["edges"] if edge["kind"] == kind]


@pytest.fixture
async def listed():
    run = Run(bank=FakeBankGateway(world(listed="PAYEEHOUSE Ltd")))
    await run.start()
    return await run.journal.load_progress(ALERT)


async def test_graph_links_a_candidate_to_the_party_that_was_screened(listed):
    snapshot = listed.graph_snapshot

    hits = _edges(snapshot, "CANDIDATE_HIT")

    assert [(e["source"], e["target"], e["score"], e["confirmed"], e["unresolved"]) for e in hits] == [
        ("entity:PAYEEHOUSE", "list_entry:EXR-00001", 1.0, True, False)
    ]


async def test_graph_retains_the_discounted_article_without_the_text_or_claims(listed):
    snapshot = listed.graph_snapshot

    mentions = _edges(snapshot, "MENTIONED_IN")

    assert [(edge["source"], edge["target"], edge["relevance"], edge["matched_identifiers"]) for edge in mentions] == [
        ("entity:PAYEEHOUSE", "article:MED-00001", "discounted", ["name", "jurisdiction"])
    ]


class FailedScreeningSave(MemoryJournal):
    """The funnel can finish while the store is still writing screening."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    async def save_step(self, alert_id, step, payload, graph_snapshot):
        if step is Step.SCREENING:
            await asyncio.sleep(0)
            raise self.error
        await super().save_step(alert_id, step, payload, graph_snapshot)


@pytest.mark.parametrize("error", [Stopped, asyncio.CancelledError], ids=["write-failed", "cancelled"])
async def test_funnel_checkpoint_does_not_leak_a_screening_save_that_failed(error):
    run = Run(FakeBankGateway(world(listed="PAYEEHOUSE Ltd")), journal=FailedScreeningSave(error))

    with pytest.raises(error):
        await run.start()
    progress = await run.journal.load_progress(ALERT)

    kinds = {node["kind"] for node in progress.graph_snapshot["nodes"]}
    assert (Step.FUNNEL_ACTIVITY in progress.findings, kinds & {"list_entry", "article"}) == (True, set())


async def test_restarting_after_the_screening_checkpoint_keeps_both_links_once():
    run = Run(FakeBankGateway(world(listed="PAYEEHOUSE Ltd")), journal=StoppingJournal(Step.SCREENING))
    with pytest.raises(Stopped):
        await run.start()

    resumed = Run(run.bank, journal=run.journal)
    await resumed.start()
    progress = await run.journal.load_progress(ALERT)

    targets = [e["target"] for e in progress.graph_snapshot["edges"] if e["kind"] in {"CANDIDATE_HIT", "MENTIONED_IN"}]
    assert (sorted(targets), resumed.model.calls) == (["article:MED-00001", "list_entry:EXR-00001"], [])


async def test_a_failed_read_does_not_create_a_mention():
    model = FakeModelClient(answers() | {"article_facts": [ModelUnavailable()]})
    run = Run(FakeBankGateway(world(listed="PAYEEHOUSE Ltd")), model=model)

    await run.start()
    progress = await run.journal.load_progress(ALERT)

    assert _edges(progress.graph_snapshot, "MENTIONED_IN") == []


@pytest.mark.slow
async def test_reopening_the_journal_retains_where_both_comparisons_came_from(tmp_path):
    path = tmp_path / "journal.sqlite"
    async with open_journal(path, clock=FakeClock()) as journal:
        await Run(FakeBankGateway(world(listed="PAYEEHOUSE Ltd")), journal=journal).start()

    async with open_journal(path, clock=FakeClock()) as journal:
        saved = await journal.load_progress(ALERT)

    origins = {
        edge["target"]: (
            edge["provenance"]["endpoint"],
            edge["provenance"]["asked_by"],
            edge["provenance"]["source"]["record_id"],
            edge["provenance"]["source"]["as_of"],
        )
        for edge in saved.graph_snapshot["edges"]
        if edge["kind"] in {"CANDIDATE_HIT", "MENTIONED_IN"}
    }
    assert origins == {
        "list_entry:EXR-00001": ("/v1/screening/search", "screening", "EXR-00001", None),
        "article:MED-00001": ("/v1/media/{article_id}", "screening", "MED-00001", "2026-05-15"),
    }
