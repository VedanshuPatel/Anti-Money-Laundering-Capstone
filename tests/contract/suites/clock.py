"""What every Clock does. Fixture: `clock`."""


class ClockSuite:
    def test_clock_now_carries_a_time_zone(self, clock):
        assert clock.now().tzinfo is not None

    async def test_clock_sleep_advances_monotonic_by_at_least_the_seconds(self, clock):
        before = clock.monotonic()

        await clock.sleep(0.01)

        assert clock.monotonic() - before >= 0.01

    async def test_clock_sleep_advances_now_by_at_least_the_seconds(self, clock):
        before = clock.now()

        await clock.sleep(0.01)

        assert (clock.now() - before).total_seconds() >= 0.01

    def test_clock_monotonic_never_goes_backwards(self, clock):
        first = clock.monotonic()

        second = clock.monotonic()

        assert second >= first
