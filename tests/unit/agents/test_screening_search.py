"""Journal ordering, recovery and isolation of sanctions searches."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, MemoryJournal, WorldBuilder
from aml_agent.contracts import CallContext, ScreeningSearch

NAME = "Vale Harbor Ltd"


async def test_search_records_attempt_before_sending():
    from aml_agent.agents.screening_media import ScreeningSession

    journal = MemoryJournal()
    observed = []

    # Observe the durable count at the gateway boundary before returning a real fake-bank response.
    class CheckingBank(FakeBankGateway):
        async def search_screening(self, ctx: CallContext, name: str) -> ScreeningSearch:
            observed.append(await journal.screening_attempts(ctx.alert_id, "vale harbor"))
            return await super().search_screening(ctx, name)

    session = ScreeningSession(CheckingBank(WorldBuilder().build()), journal, FakeClock())

    await session.search("alert", NAME, max_attempts=3)

    assert observed == [1]


@pytest.mark.parametrize(
    ("failures", "used", "limit", "attempts"),
    [
        pytest.param(1, 0, 3, [(1, 503), (2, 200)], id="one-timeout"),
        pytest.param(2, 0, 3, [(1, 503), (2, 503), (3, 200)], id="last-chance"),
        pytest.param("always", 0, 3, [(1, 503), (2, 503), (3, 503)], id="S-01"),
        pytest.param("always", 0, 2, [(1, 503), (2, 503)], id="P-02"),
        pytest.param(1, 2, 3, [(3, 503)], id="R-09"),
        pytest.param(0, 3, 3, [], id="no-fourth-attempt"),
    ],
)
async def test_search_counts_timeouts_against_the_remaining_budget(failures, used, limit, attempts):
    from aml_agent.agents.screening_media import ScreeningSession

    world = WorldBuilder()
    key = world.fault(NAME, failures=failures)
    session = ScreeningSession(FakeBankGateway(world.build()), MemoryJournal(), FakeClock())
    await session.journal.record_screening_attempt("alert", key, used)

    search = await session.search("alert", NAME, max_attempts=limit)

    assert [(a.n, a.http_status) for a in search.attempts] == attempts


async def test_search_serializes_same_service_key_across_alerts():
    import asyncio

    from aml_agent.agents.screening_media import ScreeningSession

    events = []

    # Yield once inside the fake endpoint so overlapping requests would both enter before either leaves.
    class YieldingBank(FakeBankGateway):
        async def search_screening(self, ctx: CallContext, name: str) -> ScreeningSearch:
            events.append(("start", ctx.alert_id))
            await asyncio.sleep(0)
            events.append(("end", ctx.alert_id))
            return await super().search_screening(ctx, name)

    session = ScreeningSession(YieldingBank(WorldBuilder().build()), MemoryJournal(), FakeClock())

    await asyncio.gather(
        session.search("first", NAME, max_attempts=3),
        session.search("second", "VALE HARBOR LLC", max_attempts=3),
    )

    assert events == [("start", "first"), ("end", "first"), ("start", "second"), ("end", "second")]
