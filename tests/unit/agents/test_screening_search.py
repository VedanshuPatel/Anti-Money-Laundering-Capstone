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
