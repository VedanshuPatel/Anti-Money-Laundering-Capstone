"""What the clock, journal and trace fakes add beyond their shared suites."""

from datetime import UTC, datetime, timedelta

import pytest

from aml_agent.adapters.fakes import FakeClock, MemoryJournal
from tests.contract.suites.samples import RUN, alert_row

START = datetime(2026, 7, 1, 9, 0, tzinfo=UTC)


# ---------- FakeClock ----------
def test_fake_clock_refuses_a_start_without_a_time_zone():
    with pytest.raises(ValueError, match="time zone"):
        FakeClock(START.replace(tzinfo=None))


def test_fake_clock_refuses_to_go_backwards():
    clock = FakeClock()

    with pytest.raises(ValueError, match="backwards"):
        clock.advance(-1)


def test_fake_clock_starts_at_the_time_given():
    assert FakeClock(START).now() == START


async def test_fake_clock_sleep_moves_time_by_exactly_the_seconds():
    clock = FakeClock(START)

    await clock.sleep(30)

    assert clock.now() == START + timedelta(seconds=30)


async def test_fake_clock_records_each_sleep():
    clock = FakeClock(START)
    await clock.sleep(0.5)

    await clock.sleep(8)

    assert clock.sleeps == [0.5, 8]


def test_fake_clock_advance_moves_time_without_a_sleep():
    clock = FakeClock(START)

    clock.advance(60)

    assert clock.monotonic() == 60


# ---------- MemoryJournal ----------
async def test_memory_journal_keeps_operational_exceptions():
    journal = MemoryJournal()
    await journal.open_run(RUN)

    await journal.record_exception("ALR-W001", "review_date_out_of_range", "2024-12-31")

    assert journal.exceptions == [("ALR-W001", "review_date_out_of_range", "2024-12-31")]


async def test_memory_journal_keeps_why_an_alert_is_held():
    journal = MemoryJournal()
    await journal.open_run(RUN)
    await journal.record_seen(alert_row())

    await journal.hold_for_operator("ALR-W001", "post_unconfirmed")

    assert journal.held == {"ALR-W001": "post_unconfirmed"}
