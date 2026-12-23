"""Every call leaves one trace entry (plan §9.3)."""

from decimal import Decimal

import httpx
import pytest

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryTraceSink
from aml_agent.contracts import NO_ALERT, CallContext, ModelRefused, NotFound, Usage
from aml_agent.observability.cost import Price
from aml_agent.observability.summary import CODE_NOTE, REVIEWER, WRITER_NOTE
from aml_agent.pipeline.tracing import TracingBankGateway, TracingModelClient, tracing_step
from aml_agent.ports import BankGateway
from tests.contract.suites.bank import BankGatewaySuite, suite_world
from tests.contract.suites.samples import ACTIVITY, activity_call
from tests.unit.pipeline._cases import ALERT, REFUSED, Run, StandInReviewer, world

CTX = CallContext(alert_id=ALERT, component="flow")


def _bank():
    trace = MemoryTraceSink()
    return TracingBankGateway(FakeBankGateway(world()), trace, FakeClock()), trace


def _model(answer, primary="fake", prices=None):
    trace = MemoryTraceSink()
    client = FakeModelClient({"funnel_activity": [answer]})
    return TracingModelClient(client, trace, FakeClock(), primary=primary, prices=prices or {}), trace


class _ModelWithUsage:
    """Answers one call with 1,000 tokens in and 500 out."""

    async def complete(self, call):
        result = await FakeModelClient({"funnel_activity": [ACTIVITY]}).complete(call)
        return result.model_copy(update={"usage": Usage(input_tokens=1000, output_tokens=500)})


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


async def test_trace_has_the_probe_of_an_open_breaker():
    # The service is down for the first two requests, then answers the probe.
    replies = [httpx.Response(500, json={})] * 2 + [httpx.Response(200, json={"status": "ok", "dataset": "x"})]
    replies += [httpx.Response(200, json={"policies": []})]
    transport, clock, trace = httpx.MockTransport(lambda request: replies.pop(0)), FakeClock(), MemoryTraceSink()

    async with open_bank_gateway(
        "http://bank.test",
        clock=clock,
        breaker_failures=2,
        probe_seconds=30,
        transport=transport,
        traced=lambda gateway: TracingBankGateway(gateway, trace, clock),
    ) as bank:
        await bank.list_policies(CTX)

    assert [(entry.agent, entry.input_source) for entry in trace.entries(NO_ALERT)] == [("breaker", "health")]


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


async def test_trace_of_a_model_call_has_its_cost_at_the_price_of_the_platform_that_answered():
    prices = {"fake": Price(Decimal(2), Decimal(10)), "other": Price(Decimal(50), Decimal(50))}
    trace = MemoryTraceSink()
    model = TracingModelClient(_ModelWithUsage(), trace, FakeClock(), primary="other", prices=prices)

    await model.complete(activity_call())

    assert [entry.cost_usd for entry in trace.entries(ALERT)] == [Decimal("0.007")]


async def test_trace_of_a_model_call_with_no_price_has_no_cost():
    model, trace = _model(ACTIVITY)

    await model.complete(activity_call())

    assert [entry.cost_usd for entry in trace.entries(ALERT)] == [None]


# ---------- reviews of the draft ----------
def _reviews(run):
    return [
        (entry.input_source, entry.output["passed"]) for entry in run.trace.entries(ALERT) if entry.agent == REVIEWER
    ]


async def test_run_traces_each_review_and_who_wrote_the_note():
    run = Run(reviewer=StandInReviewer(REFUSED))

    await run.start()

    assert _reviews(run) == [(WRITER_NOTE, False), (WRITER_NOTE, True)]


async def test_run_traces_the_review_of_the_note_code_writes_after_the_repairs():
    run = Run(reviewer=StandInReviewer(REFUSED, REFUSED, REFUSED))

    await run.start()

    assert _reviews(run) == [(WRITER_NOTE, False)] * 3 + [(CODE_NOTE, True)]


async def test_trace_of_a_review_names_the_check_that_refused_the_draft():
    run = Run(reviewer=StandInReviewer(REFUSED))

    await run.start()

    refused = next(entry for entry in run.trace.entries(ALERT) if entry.agent == REVIEWER)
    assert [failure["check"] for failure in refused.output["failures"]] == ["facts"]


# ---------- the wrapper changes nothing ----------
class TestTracingBankGateway(BankGatewaySuite):
    @pytest.fixture
    def gateway(self):
        return TracingBankGateway(FakeBankGateway(suite_world()), MemoryTraceSink(), FakeClock())
