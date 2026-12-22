"""Each in-memory fake passes the shared suite for its interface (docs/contracts.md section 7)."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryJournal, MemoryTraceSink
from tests.contract.suites.bank import BankGatewaySuite, suite_world
from tests.contract.suites.clock import ClockSuite
from tests.contract.suites.journal import JournalSuite
from tests.contract.suites.model import ModelClientSuite
from tests.contract.suites.samples import ACTIVITY, activity_call
from tests.contract.suites.trace import TraceSinkSuite


class TestFakeClock(ClockSuite):
    @pytest.fixture
    def clock(self):
        return FakeClock()


class TestMemoryTraceSink(TraceSinkSuite):
    @pytest.fixture
    def sink(self):
        return MemoryTraceSink()

    @pytest.fixture
    def read_back(self, sink):
        return lambda alert_id: list(sink.entries(alert_id))


class TestMemoryJournal(JournalSuite):
    @pytest.fixture
    def journal(self):
        return MemoryJournal()


class TestFakeModelClient(ModelClientSuite):
    @pytest.fixture
    def client(self):
        return FakeModelClient({"funnel_activity": [ACTIVITY]})

    @pytest.fixture
    def answerable_call(self):
        return activity_call()


class TestFakeBankGateway(BankGatewaySuite):
    @pytest.fixture
    def gateway(self):
        return FakeBankGateway(suite_world())
