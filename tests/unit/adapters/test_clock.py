"""Clock contracts that do not depend on elapsed wall time."""

import asyncio
from datetime import UTC

from aml_agent.adapters.clock import SystemClock


def test_system_clock_uses_utc():
    assert SystemClock().now().tzinfo is UTC


async def test_zero_delay_yields_to_other_pending_work():
    ready = asyncio.Event()
    asyncio.get_running_loop().call_soon(ready.set)

    await SystemClock().sleep(0)

    assert ready.is_set()


def test_monotonic_readings_do_not_decrease():
    clock = SystemClock()
    before = clock.monotonic()

    after = clock.monotonic()

    assert after >= before
