"""A model platform that gives scripted replies, so routing is tested with no SDK and no network."""

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.platform import PlatformModelClient, PlatformReply
from aml_agent.contracts import Usage
from aml_agent.resilience.retry import RequestFailed
from tests.contract.suites.samples import activity_call

GOOD = '{"judgment": "consistent", "quote": "Freight receipts"}'
PROBE = activity_call("none")


def failures(count: int) -> list[Exception]:
    return [RequestFailed("HTTP 500") for _ in range(count)]


class ScriptedPlatform(PlatformModelClient):
    """Gives each reply in turn, then good answers. A probe takes its own replies, then succeeds."""

    def __init__(self, name: str, clock: FakeClock, *replies: Exception | str) -> None:
        super().__init__(name, f"{name}-model", probe_call=PROBE, clock=clock, breaker_failures=5, probe_seconds=30)
        self.replies = list(replies)
        self.probes: list[Exception | str] = []
        self.sent = 0

    async def send(self, call) -> PlatformReply:
        if call is PROBE:
            reply = self.probes.pop(0) if self.probes else GOOD
        else:
            self.sent += 1
            reply = self.replies.pop(0) if self.replies else GOOD
        if isinstance(reply, Exception):
            raise reply
        return PlatformReply(text=reply, usage=Usage(input_tokens=10, output_tokens=2))
