"""The checks before the first alert."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, WorldBuilder
from aml_agent.contracts import ModelRefused, ServiceUnavailable
from aml_agent.resilience.failure import RequestFailed
from aml_agent.resilience.retry import BreakerOpen
from aml_agent.runtime.preflight import may_start, preflight
from tests.unit.policy._config import TABLE, live_policies


async def _answers():
    return None


async def _down():
    raise RequestFailed("HTTP 401")


async def _breaker_opens():
    raise BreakerOpen("foundry") from RequestFailed("HTTP 401")


async def _refuses():
    raise ModelRefused("no")


WORKING = {"foundry": _answers, "bedrock": _answers}


def _bank(change=lambda policies: policies, *, empty_queue: bool = False):
    world = WorldBuilder()
    for policy_id, text in change({item.policy_id: item.text.text for item in live_policies()}).items():
        world.policy(policy_id, text)
    if not empty_queue:
        world.company("Customer Ltd", entity_id="CUST")
        world.account("CUST", in_bank=True, account_id="NMB-1")
        world.alert(
            customer_id="CUST",
            account_id="NMB-1",
            triggered=(),
            alert_date="2026-08-01",
            review_date="2026-08-09",
            alert_id="ALR-1",
        )
    return FakeBankGateway(world.build())


async def _check(bank=None, models=WORKING):
    return await preflight(bank or _bank(), models, TABLE)


def _not_ok(checks):
    return {check.name: check.result.value for check in checks if check.result.value != "ok"}


# ---------- everything works ----------
async def test_preflight_with_everything_up_finds_nothing_wrong():
    assert _not_ok(await _check()) == {}


async def test_preflight_never_searches_a_name():
    bank = _bank()

    await _check(bank)

    assert "search_screening" not in [call.method for call in bank.calls]


async def test_preflight_sends_no_alert_id():
    bank = _bank()

    await _check(bank)

    assert {call.ctx.alert_id for call in bank.calls} == {"none"}


# ---------- the service ----------
async def test_preflight_with_the_service_down_asks_it_nothing_more():
    bank = _bank()
    bank.fail_next("health", ServiceUnavailable("down"))

    await _check(bank)

    assert [call.method for call in bank.calls] == ["health"]


@pytest.mark.parametrize("method", ["health", "list_alerts", "list_policies", "get_policy"])
async def test_preflight_with_a_failed_request_does_not_let_the_run_start(method):
    bank = _bank()
    bank.fail_next(method, ServiceUnavailable("down"))

    assert not may_start(await _check(bank))


async def test_preflight_warns_when_the_alert_queue_is_empty():
    assert _not_ok(await _check(_bank(empty_queue=True))) == {"alert queue": "warning"}


async def test_preflight_lets_the_run_start_when_the_queue_is_empty():
    assert may_start(await _check(_bank(empty_queue=True)))


# ---------- the policies ----------
@pytest.mark.parametrize(
    ("change", "found"),
    [
        pytest.param(
            lambda policies: policies | {"POL-ALERT-2026": "Effective 2026-07-01.\nOther text."},
            {"POL-ALERT-2026": "warning"},
            id="changed",
        ),
        pytest.param(
            lambda policies: policies | {"POL-SCREEN-2027": "Effective 2027-01-01."},
            {"POL-SCREEN-2027": "warning"},
            id="new",
        ),
        pytest.param(
            lambda policies: {key: text for key, text in policies.items() if key != "POL-SCREEN-2026"},
            {"POL-SCREEN-2026": "warning"},
            id="missing",
        ),
    ],
)
async def test_preflight_warns_of_a_policy_that_differs_from_the_reviewed_text(change, found):
    assert _not_ok(await _check(_bank(change))) == found


async def test_preflight_lets_the_run_start_with_a_warning():
    changed = _bank(lambda policies: policies | {"POL-SCREEN-2027": "Effective 2027-01-01."})

    assert may_start(await _check(changed))


# ---------- the models ----------
async def test_preflight_warns_when_one_platform_is_down():
    assert _not_ok(await _check(models={"foundry": _down, "bedrock": _answers})) == {"foundry": "warning"}


async def test_preflight_fails_when_every_platform_is_down():
    checks = await _check(models={"foundry": _down, "bedrock": _down})

    assert _not_ok(checks) == {"foundry": "failed", "bedrock": "failed"}


async def test_preflight_counts_a_refusal_as_an_answer():
    assert _not_ok(await _check(models={"foundry": _refuses, "bedrock": _answers})) == {}


async def test_preflight_tells_why_a_platform_is_down_when_its_breaker_opened():
    checks = await _check(models={"foundry": _breaker_opens, "bedrock": _answers})

    assert [check.detail for check in checks if check.name == "foundry"] == ["HTTP 401"]
