"""The real clock passes the shared suite (docs/contracts.md section 7)."""

import pytest

from aml_agent.adapters.clock import SystemClock
from tests.contract.suites.clock import ClockSuite


@pytest.mark.slow
class TestSystemClock(ClockSuite):
    @pytest.fixture
    def clock(self):
        return SystemClock()
