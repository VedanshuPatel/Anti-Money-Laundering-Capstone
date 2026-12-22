"""The HTTP gateway passes the shared suite against the kit's own service (docs/contracts.md section 7)."""

import json
import threading

import pytest

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.fakes import FakeClock
from tests.contract.suites.bank import BankGatewaySuite, suite_world
from tests.unit.adapters.fakes._kit import kit_runtime


@pytest.mark.slow
class TestHttpBankGateway(BankGatewaySuite):
    @pytest.fixture
    def service_url(self, tmp_path):
        (tmp_path / "dataset.json").write_text(json.dumps(suite_world()), encoding="utf-8")
        server = kit_runtime().create_server(tmp_path, tmp_path / "state.sqlite", port=0)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_address[1]}"
        server.shutdown()
        server.server_close()
        thread.join()

    @pytest.fixture
    async def gateway(self, service_url):
        async with open_bank_gateway(service_url, clock=FakeClock(), breaker_failures=5, probe_seconds=30) as gateway:
            yield gateway
