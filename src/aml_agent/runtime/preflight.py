"""The checks before the first alert (plan §4). They never search a name: that would use up a screening attempt."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from aml_agent.contracts import BankError, CallContext, EditionStatus, ModelError
from aml_agent.policy import SettingsTable, edition_status
from aml_agent.policy.editions import FAMILY_PREFIX
from aml_agent.ports import BankGateway
from aml_agent.resilience.failure import RequestFailed
from aml_agent.resilience.retry import BreakerOpen

type ModelProbe = Callable[[], Awaitable[object]]
"""One small call to one platform. It raises when the platform can't be reached."""


class Result(StrEnum):
    OK = "ok"
    WARNING = "warning"
    """The run may start. A person should read it first."""
    FAILED = "failed"
    """The run can't work."""


@dataclass(frozen=True)
class Check:
    name: str
    result: Result
    detail: str = ""


def may_start(checks: list[Check]) -> bool:
    return all(check.result is not Result.FAILED for check in checks)


async def preflight(bank: BankGateway, models: Mapping[str, ModelProbe], settings_table: SettingsTable) -> list[Check]:
    ctx = CallContext.outside_alert("preflight")
    service = await _service(ctx, bank)
    queue = [await _queue(ctx, bank)] if service.result is Result.OK else []
    policies = await _policies(ctx, bank, settings_table) if service.result is Result.OK else []
    return [service, *queue, *policies, *await _models(models)]


async def _service(ctx: CallContext, bank: BankGateway) -> Check:
    try:
        health = await bank.health(ctx)
    except BankError as error:
        return Check("bank service", Result.FAILED, _told(error))
    return Check("bank service", Result.OK if health.status == "ok" else Result.FAILED, f"it says {health.status}")


async def _queue(ctx: CallContext, bank: BankGateway) -> Check:
    """Confirm the queue can be read and warn if it is empty (plan §12, build-plan §10)."""
    try:
        found = await bank.list_alerts(ctx)
    except BankError as error:
        return Check("alert queue", Result.FAILED, _told(error))
    count = len(found.alerts) + len(found.invalid)
    if count == 0:
        return Check("alert queue", Result.WARNING, "the queue is empty")
    return Check("alert queue", Result.OK, f"{count} alert{'s' if count != 1 else ''}")


async def _policies(ctx: CallContext, bank: BankGateway, table: SettingsTable) -> list[Check]:
    """Each procedure the service holds against the reviewed text, and each reviewed one the service lacks."""
    try:
        listed = [
            item.policy_id
            for item in (await bank.list_policies(ctx)).policies
            if item.policy_id.startswith(tuple(FAMILY_PREFIX.values()))
        ]
        found = {policy_id: edition_status(await bank.get_policy(ctx, policy_id), table) for policy_id in listed}
    except BankError as error:
        return [Check("policies", Result.FAILED, _told(error))]
    checks = [
        Check(policy_id, Result.OK)
        if status is EditionStatus.KNOWN
        else Check(policy_id, Result.WARNING, f"the policy text is {status.value}")
        for policy_id, status in found.items()
    ]
    missing = sorted(set(table.editions) - set(found))
    return checks + [Check(policy_id, Result.WARNING, "the service has no such policy") for policy_id in missing]


async def _models(models: Mapping[str, ModelProbe]) -> list[Check]:
    """One platform that is down is a warning, because calls go to the other. With none, nothing can be read."""
    down: dict[str, str] = {}
    for name, probe in models.items():
        try:
            await probe()
        except (RequestFailed, BreakerOpen) as error:
            down[name] = _told(error)
        except ModelError:
            pass  # A refusal or an answer of the wrong shape is still an answer.
    worst = Result.FAILED if len(down) == len(models) else Result.WARNING
    return [Check(name, worst if name in down else Result.OK, down.get(name, "")) for name in models]


def _told(error: Exception) -> str:
    """What went wrong. An open breaker says only that something did, so its cause is told instead."""
    if isinstance(error, BreakerOpen) and error.__cause__ is not None:
        return str(error.__cause__)
    return f"{type(error).__name__}: {error}"
