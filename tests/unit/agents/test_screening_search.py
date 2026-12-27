"""Journal ordering, recovery and isolation of sanctions searches."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, MemoryJournal, WorldBuilder
from aml_agent.contracts import CallContext, ScreeningNotSent, ScreeningSearch, ScreeningTimeout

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
    ("failures", "used", "attempts"),
    [
        pytest.param(1, 0, [(1, 503), (2, 200)], id="one-timeout"),
        pytest.param(2, 0, [(1, 503), (2, 503), (3, 200)], id="last-chance"),
        pytest.param("always", 0, [(1, 503), (2, 503), (3, 503)], id="S-01"),
        pytest.param(1, 2, [(3, 503)], id="R-09"),
        pytest.param(0, 3, [], id="no-fourth-attempt"),
    ],
)
async def test_search_counts_timeouts_against_the_remaining_budget(failures, used, attempts):
    from aml_agent.agents.screening_media import ScreeningSession

    world = WorldBuilder()
    key = world.fault(NAME, failures=failures)
    session = ScreeningSession(FakeBankGateway(world.build()), MemoryJournal(), FakeClock())
    await session.journal.record_screening_attempt("alert", key, used)

    search = await session.search("alert", NAME, max_attempts=3)

    assert [(a.n, a.http_status) for a in search.attempts] == attempts


@pytest.mark.parametrize(
    ("failures", "used", "waits"),
    [
        pytest.param(0, 0, [], id="answered-at-once"),
        pytest.param(1, 0, [2], id="one-timeout"),
        pytest.param("always", 0, [2, 5], id="all-three-attempts"),
        pytest.param(0, 2, [5], id="resumed-before-the-last"),
    ],
)
async def test_search_waits_longer_before_each_new_attempt(failures, used, waits):
    from aml_agent.agents.screening_media import ScreeningSession

    world, clock = WorldBuilder(), FakeClock()
    key = world.fault(NAME, failures=failures)
    session = ScreeningSession(FakeBankGateway(world.build()), MemoryJournal(), clock)
    await session.journal.record_screening_attempt("alert", key, used)

    await session.search("alert", NAME, max_attempts=3)

    assert clock.sleeps == waits


async def test_search_resumes_the_saved_answer_without_repeating_a_completed_search():
    from aml_agent.agents.screening_media import ScreeningSession

    world, journal = WorldBuilder(), MemoryJournal()
    world.fault(NAME, failures=1)
    bank = FakeBankGateway(world.build())
    first = await ScreeningSession(bank, journal, FakeClock()).search("A", NAME, max_attempts=3)

    resumed = await ScreeningSession(bank, journal, FakeClock()).search("A", NAME, max_attempts=3)

    assert (resumed, len(bank.calls)) == (first, 2)


@pytest.mark.parametrize(
    ("sent", "unsent", "calls", "recorded", "failure"),
    [
        pytest.param(0, 1, 2, [(1, 200)], None, id="connection-recovers"),
        pytest.param(2, 1, 4, [(1, 503), (2, 503), (3, 200)], None, id="reuse-last-reservation"),
        pytest.param(0, 4, 3, [], "screening_not_sent", id="bounded-connection-failures"),
        pytest.param(1, 4, 4, [(1, 503)], "screening_not_sent", id="retain-sent-attempt"),
    ],
)
async def test_search_retries_an_unsent_request_without_spending_a_service_attempt(
    sent, unsent, calls, recorded, failure
):
    from aml_agent.agents.screening_media import ScreeningSession

    bank, journal = FakeBankGateway(WorldBuilder().build()), MemoryJournal()
    if sent:
        bank.fail_next("search_screening", ScreeningTimeout(), times=sent)
    bank.fail_next("search_screening", ScreeningNotSent(), times=unsent)
    session = ScreeningSession(bank, journal, FakeClock())

    result = await session.search("A", NAME, max_attempts=3)

    assert (
        len(bank.calls),
        [(a.n, a.http_status) for a in result.attempts],
        await journal.screening_attempts("A", "vale harbor"),
        result.failure,
    ) == (calls, recorded, len(recorded), failure)


async def test_unsent_search_waits_and_still_leaves_all_three_attempts():
    from aml_agent.agents.screening_media import ScreeningSession

    bank, clock = FakeBankGateway(WorldBuilder().build()), FakeClock()
    bank.fail_next("search_screening", ScreeningNotSent())
    bank.fail_next("search_screening", ScreeningTimeout(), times=2)
    session = ScreeningSession(bank, MemoryJournal(), clock)

    result = await session.search("A", NAME, max_attempts=3)

    assert ([(a.n, a.http_status) for a in result.attempts], clock.sleeps) == (
        [(1, 503), (2, 503), (3, 200)],
        [2, 5, 5],
    )


async def test_unsent_search_releases_only_the_last_reservation_for_retry():
    from aml_agent.agents.screening_media import ScreeningSession

    bank, journal = FakeBankGateway(WorldBuilder().build()), MemoryJournal()
    bank.fail_next("search_screening", ScreeningTimeout(), times=2)
    bank.fail_next("search_screening", ScreeningNotSent(), times=3)
    await ScreeningSession(bank, journal, FakeClock()).search("A", NAME, max_attempts=3)

    resumed = await ScreeningSession(bank, journal, FakeClock()).search("A", NAME, max_attempts=3)

    assert [(a.n, a.http_status) for a in resumed.attempts] == [(1, 503), (2, 503), (3, 200)]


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


async def test_search_by_a_second_alert_has_its_own_attempts_when_the_first_used_all_of_its_own():
    from aml_agent.agents.screening_media import ScreeningSession

    world = WorldBuilder()
    world.fault(NAME, failures=4)
    session = ScreeningSession(FakeBankGateway(world.build()), MemoryJournal(), FakeClock())
    await session.search("first", NAME, max_attempts=3)

    search = await session.search("second", NAME, max_attempts=3)

    assert [(attempt.n, attempt.http_status) for attempt in search.attempts] == [(1, 503), (2, 200)]
