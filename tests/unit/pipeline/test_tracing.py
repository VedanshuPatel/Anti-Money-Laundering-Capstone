"""Every call leaves one trace entry (plan §9.3)."""

import httpx
import pytest

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryTraceSink
from aml_agent.contracts import CallContext, ModelRefused, NotFound
from aml_agent.pipeline.tracing import TracingBankGateway, TracingModelClient, tracing_step
from aml_agent.ports import BankGateway
from tests.contract.suites.bank import BankGatewaySuite, suite_world
from tests.contract.suites.samples import ACTIVITY, activity_call
from tests.unit.pipeline._cases import ALERT, Run, world

CTX = CallContext(alert_id=ALERT, component="flow")


def _bank():
    trace = MemoryTraceSink()
    return TracingBankGateway(FakeBankGateway(world()), trace, FakeClock()), trace


def _model(answer, primary="fake"):
    trace = MemoryTraceSink()
    client = FakeModelClient({"funnel_activity": [answer]})
    return TracingModelClient(client, trace, FakeClock(), primary=primary), trace


# ---------- a whole alert ----------
async def test_run_traces_every_bank_request():
    run = Run()

    await run.start()

    traced = [entry.input_source.split()[0] for entry in run.trace.entries(ALERT)]
    assert sorted(name for name in traced if hasattr(BankGateway, name)) == sorted(c.method for c in run.bank.calls)


async def test_run_traces_every_model_call():
    run = Run()

    await run.start()

    traced = [entry.prompt_id for entry in run.trace.entries(ALERT) if entry.prompt_id]
    assert traced == [call.prompt.prompt_id for call in run.model.calls]


async def test_run_names_the_step_and_the_agent_of_steps_that_run_side_by_side():
    run = Run()

    await run.start()

    wanted = ("get_document", "search_screening", "get_article", "post_review")
    found = {
        (entry.input_source.split()[0], entry.step, entry.agent)
        for entry in run.trace.entries(ALERT)
        if entry.input_source.startswith(wanted)
    }
    assert found == {
        ("get_document", "documents", "documents"),
        ("get_document", "second_reads", "documents"),
        ("search_screening", "screening", "screening"),
        ("get_article", "screening", "screening"),
        ("get_article", "second_reads", "screening"),
        ("post_review", "post", "pipeline"),
    }


# ---------- bank requests ----------
async def test_trace_of_a_bank_request_says_what_was_asked():
    bank, trace = _bank()

    with tracing_step("flow"):
        await bank.get_account(CTX, "NMB-C")

    [entry] = trace.entries(ALERT)
    assert (entry.step, entry.agent, entry.input_source, entry.error) == ("flow", "flow", "get_account NMB-C", None)


async def test_trace_of_a_failed_bank_request_names_the_error():
    bank, trace = _bank()

    with pytest.raises(NotFound):
        await bank.get_account(CTX, "NMB-404")

    assert [entry.error for entry in trace.entries(ALERT)] == ["NotFound"]


async def test_trace_of_a_bank_request_counts_its_retries():
    replies = [httpx.Response(500, json={}), httpx.Response(500, json={}), httpx.Response(200, json={"policies": []})]
    transport, clock, trace = httpx.MockTransport(lambda request: replies.pop(0)), FakeClock(), MemoryTraceSink()

    async with open_bank_gateway(
        "http://bank.test", clock=clock, breaker_failures=5, probe_seconds=30, transport=transport
    ) as bank:
        await TracingBankGateway(bank, trace, clock).list_policies(CTX)

    assert [entry.retries for entry in trace.entries(ALERT)] == [2]


# ---------- model calls ----------
async def test_trace_of_a_model_call_says_which_model_and_prompt_answered():
    model, trace = _model(ACTIVITY)

    await model.complete(activity_call())

    [entry] = trace.entries(ALERT)
    assert (entry.provider, entry.model, entry.prompt_id, entry.prompt_version, entry.fallback, entry.replayed) == (
        "fake",
        "fake",
        "funnel_activity",
        "1",
        False,
        False,
    )


async def test_trace_of_a_model_call_shows_when_the_fallback_answered():
    model, trace = _model(ACTIVITY, primary="foundry")

    await model.complete(activity_call())

    assert [entry.fallback for entry in trace.entries(ALERT)] == [True]


async def test_trace_of_a_failed_model_call_names_the_error():
    model, trace = _model(ModelRefused("no"))

    with pytest.raises(ModelRefused):
        await model.complete(activity_call())

    assert [entry.error for entry in trace.entries(ALERT)] == ["ModelRefused"]


# ---------- the wrapper changes nothing ----------
class TestTracingBankGateway(BankGatewaySuite):
    @pytest.fixture
    def gateway(self):
        return TracingBankGateway(FakeBankGateway(suite_world()), MemoryTraceSink(), FakeClock())
