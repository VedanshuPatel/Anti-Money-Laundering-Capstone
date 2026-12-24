"""Live runs start only when the service and a model platform answer, and wait while both platforms are down."""

from types import SimpleNamespace

import pytest

from aml_agent.adapters.clock import SystemClock
from aml_agent.adapters.fakes import FakeBankGateway, FakeClock
from aml_agent.app import Connections
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.resilience.failure import RequestFailed
from evals import build_half
from tests.evals._kit_service import BUILD_HALF, DEV, free_port, kit_service
from tests.evals._silent_model import SilentModel
from tests.unit.pipeline._cases import world

ONE = BUILD_HALF[:1]


async def _down(call):
    raise RequestFailed("HTTP 401")


def _connections_with_no_model():
    """The service answers and neither model platform does."""
    platforms = tuple(SimpleNamespace(provider=name, attempt=_down) for name in ("foundry", "bedrock"))
    return Connections(FakeBankGateway(world()), SimpleNamespace(platforms=platforms, breakers=()), FakeClock())


# ---------- the checks before a live run ----------
def test_build_half_main_without_live_exits_with_code_2():
    with pytest.raises(SystemExit) as stopped:
        build_half.main([])

    assert stopped.value.code == 2


async def test_live_run_with_no_model_platform_starts_no_alert(tmp_path):
    settings = build_half.settings_for("down", "http://127.0.0.1:9", ONE, workers=1)

    started = await build_half.run_live(_connections_with_no_model(), settings, runs=tmp_path)

    assert (started, (tmp_path / "down" / "journal.sqlite").exists()) == (False, False)


async def test_live_run_with_no_model_platform_names_the_failed_check(tmp_path, capsys):
    settings = build_half.settings_for("down", "http://127.0.0.1:9", ONE, workers=1)

    await build_half.run_live(_connections_with_no_model(), settings, runs=tmp_path)

    assert "FAILED" in capsys.readouterr().out


# ---------- an outage of the models ----------
@pytest.mark.slow
async def test_real_run_starts_no_alert_while_every_model_breaker_is_open(tmp_path):
    model, calls_while_open = SilentModel(), []

    async def recovered():
        calls_while_open.append(model.calls)

    breaker = CircuitBreaker("foundry", probe=recovered, clock=SystemClock(), failures=1, probe_seconds=4)
    breaker.record_failure()

    with kit_service(DEV, tmp_path / "service.sqlite", free_port()) as url:
        settings = build_half.settings_for("outage", url, ONE, workers=1)
        await build_half.run(settings, live=model, runs=tmp_path, model_breakers=(breaker,))

    assert calls_while_open == [0]
