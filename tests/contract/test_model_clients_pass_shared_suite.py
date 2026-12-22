"""The model clients pass the shared suite with no credentials (docs/contracts.md section 7)."""

import pytest

from aml_agent.adapters.fakes import FakeClock, FakeModelClient
from aml_agent.adapters.model.failover import FailoverModelClient
from aml_agent.adapters.model.replay import ReplayModelClient
from tests.contract.suites.model import ModelClientSuite
from tests.contract.suites.samples import ACTIVITY, activity_call
from tests.unit.adapters.model._platform import ScriptedPlatform


class TestFailoverModelClient(ModelClientSuite):
    @pytest.fixture
    def client(self):
        clock = FakeClock()
        return FailoverModelClient(ScriptedPlatform("bedrock", clock), ScriptedPlatform("foundry", clock), clock=clock)

    @pytest.fixture
    def answerable_call(self):
        return activity_call()


class TestReplayModelClient(ModelClientSuite):
    @pytest.fixture
    async def client(self, tmp_path):
        recorder = ReplayModelClient(tmp_path, record_from=FakeModelClient({"funnel_activity": [ACTIVITY]}))
        await recorder.complete(activity_call())
        return ReplayModelClient(tmp_path)

    @pytest.fixture
    def answerable_call(self):
        return activity_call()
