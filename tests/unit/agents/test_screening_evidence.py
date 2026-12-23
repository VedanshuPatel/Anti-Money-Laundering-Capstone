"""A successful search and reading are linked to each party that used them."""

from datetime import date

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryJournal, WorldBuilder
from aml_agent.agents.articles import ArticleReader
from aml_agent.agents.screening_media import run
from aml_agent.contracts import UntrustedText
from aml_agent.graph import CaseGraph
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.resilience.screening import ScreeningSession
from tests.unit.agents._articles import story
from tests.unit.agents._screening import exercise, party, person
from tests.unit.pipeline._cases import PROMPTS


class DelayedSearch(FakeBankGateway):
    def __init__(self, data, clock):
        super().__init__(data)
        self.clock = clock

    async def search_screening(self, ctx, name):
        self.clock.advance(4)
        return await super().search_screening(ctx, name)


@pytest.mark.parametrize(
    ("primary", "alternate", "search_id", "received"),
    [
        ("Mira Holt", "Mira Holte", "scr_0000000001", "2026-01-01T00:00:04Z"),
        ("Mira Holte", "Mira Holt", "scr_0000000002", "2026-01-01T00:00:08Z"),
    ],
    ids=["best-first", "best-last"],
)
async def test_candidate_source_is_the_response_that_supplied_the_best_score(primary, alternate, search_id, received):
    subject = person("P", primary)
    spelling = subject.name.model_copy(update={"text": alternate})
    request = party(subject).model_copy(update={"name_forms": (spelling,)})
    world = WorldBuilder()
    world.list_entry(
        "Mira Holt", date_of_birth=subject.date_of_birth, nationality=subject.nationality, listed_on="2025-06-04"
    )
    clock = FakeClock()
    session = ScreeningSession(DelayedSearch(world.build(), clock), MemoryJournal(), clock)
    graph = CaseGraph("A")

    await run(
        [request],
        alert_id="A",
        session=session,
        review_date=date(2026, 6, 1),
        registry={"P": subject},
        graph=graph,
    )

    (hit,) = graph.snapshot()["edges"]
    source = hit["provenance"]["source"]
    assert (hit["score"], hit["search_id"], source["as_of"], hit["time_basis"], source["retrieved_at"]) == (
        1.0,
        search_id,
        "2025-06-04",
        "response",
        received,
    )


@pytest.fixture
async def shared_sources():
    first = person("P1", "Mira Holt")
    second = person("P2", "Mira Holt", birth="1970-10-30", city="Belfast")
    source, answer = story()
    world = WorldBuilder()
    world.list_entry("Mira Holt", date_of_birth=first.date_of_birth, nationality=first.nationality, entry_id="E")
    world.article(source.headline.text, source.text.text, article_id="N", published=source.published)
    model = FakeModelClient({"article_facts": [answer]})
    reader = ArticleReader(model, PromptRegistry(PROMPTS), UntrustedText(text="News rules", source_id="P"))
    requests = [party(item, checks=("screen", "media")) for item in (first, second)]
    graph = CaseGraph("A")
    await exercise(world, requests, [first, second], reader=reader, graph=graph)
    return graph.snapshot()


def test_two_people_share_the_source_nodes_but_have_separate_comparisons(shared_sources):
    comparisons = {(e["source"], e["target"]): e.get("relevance", e.get("confirmed")) for e in shared_sources["edges"]}

    assert comparisons == {
        ("entity:P1", "list_entry:E"): True,
        ("entity:P2", "list_entry:E"): False,
        ("entity:P1", "article:N"): "relevant",
        ("entity:P2", "article:N"): "discounted",
    }


def test_the_graph_stores_identifier_comparisons_without_copying_the_identifiers(shared_sources):
    hits = [e for e in shared_sources["edges"] if e["kind"] == "CANDIDATE_HIT"]

    assert {e["source"]: e["identifiers"]["date_of_birth"] for e in hits} == {
        "entity:P1": "agree",
        "entity:P2": "differ",
    }


def test_the_projection_excludes_names_biographical_values_and_article_text(shared_sources):
    snapshot = str(shared_sources)

    assert not any(
        value in snapshot
        for value in ("Mira", "Holt", "1982-05-16", "1970-10-30", "Ireland", "Dublin", "bribery", "Report on")
    )


async def test_screening_rejects_a_graph_from_another_alert():
    from aml_agent.contracts import GuardrailViolation

    target = person("P", "Mira Holt")
    graph = CaseGraph("other")

    with pytest.raises(GuardrailViolation, match="different alert"):
        await exercise(WorldBuilder(), [party(target)], [target], graph=graph)


async def test_recovery_marks_the_attempt_time_when_the_original_response_time_is_unknown():
    target = person("P", "Mira Holt")
    world = WorldBuilder()
    world.list_entry("Mira Holt", nationality="Ireland")
    clock, journal = FakeClock(), MemoryJournal()
    bank = DelayedSearch(world.build(), clock)
    session = ScreeningSession(bank, journal, clock)
    await session.search("A", "Mira Holt", max_attempts=3)
    graph = CaseGraph("A")

    await exercise(world, [party(target)], [target], bank=bank, journal=journal, graph=graph)

    (hit,) = graph.snapshot()["edges"]
    assert (hit["time_basis"], hit["unresolved"], len(bank.calls)) == ("attempt", True, 1)
