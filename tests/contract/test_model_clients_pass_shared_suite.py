"""The model clients pass the shared suite with no credentials (docs/contracts.md section 7)."""

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.failover import FailoverModelClient
from tests.contract.suites.model import ModelClientSuite
from tests.contract.suites.samples import activity_call
from tests.unit.adapters.model._platform import ScriptedPlatform


class TestFailoverModelClient(ModelClientSuite):
    @pytest.fixture
    def client(self):
        clock = FakeClock()
        return FailoverModelClient(ScriptedPlatform("bedrock", clock), ScriptedPlatform("foundry", clock), clock=clock)

    @pytest.fixture
    def answerable_call(self):
        return activity_call()
