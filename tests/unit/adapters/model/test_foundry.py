"""Claude on Microsoft Foundry. The SDK is real and its HTTP layer answers in memory, so nothing is sent."""

import json

import httpx2
import pytest
from anthropic import AsyncAnthropicFoundry

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.failover import FailoverModelClient
from aml_agent.adapters.model.foundry import FoundryModelClient
from aml_agent.contracts import ModelInvalidOutput, ModelRefused, ModelTruncated, ModelUnavailable
from aml_agent.resilience.breaker import BreakerState
from aml_agent.resilience.retry import BreakerOpen
from tests.contract.suites.samples import ACTIVITY, activity_call
from tests.unit.adapters.model._platform import GOOD, PROBE, ScriptedPlatform

JSON = {"content-type": "application/json"}


def _message(text=GOOD, stop_reason="end_turn"):
    content = [{"type": "text", "text": text}] if text is not None else []
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-test",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 2},
        },
    )


def _error(status, **headers):
    body = {"type": "error", "error": {"type": "x", "message": "secret text"}}
    return httpx2.Response(status, json=body, headers=headers)


class Service:
    def __init__(self):
        self.replies = [_message()]
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return httpx2.Response(reply.status_code, headers=reply.headers, content=reply.content)


@pytest.fixture
def service():
    return Service()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
async def client(service, clock):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(service))
    sdk = AsyncAnthropicFoundry(resource="test", api_key="key-for-test", http_client=http)
    client = FoundryModelClient(
        sdk, "claude-test", probe_call=PROBE, clock=clock, breaker_failures=5, probe_seconds=30, random=lambda: 1.0
    )
    yield client
    await client.breaker.aclose()


async def test_foundry_returns_the_answer_and_its_tokens(client):
    result = await client.complete(activity_call())

    assert (result.parsed, result.provider, result.usage.input_tokens) == (ACTIVITY, "foundry", 10)


async def test_foundry_thinking_is_left_out_of_the_answer(client, service):
    body = _message().json()
    body["content"].insert(0, {"type": "thinking", "thinking": "Not part of the answer.", "signature": "x"})
    service.replies = [httpx2.Response(200, json=body)]

    result = await client.complete(activity_call())

    assert (result.parsed, len(service.requests)) == (ACTIVITY, 1)


async def test_foundry_instructions_are_the_prompt_text_alone(client, service):
    await client.complete(activity_call())

    assert json.loads(service.requests[0].content)["system"] == activity_call().prompt.instructions


async def test_foundry_request_offers_no_tools_and_one_user_turn(client, service):
    await client.complete(activity_call())

    body = json.loads(service.requests[0].content)
    assert ("tools" in body, [message["role"] for message in body["messages"]]) == (False, ["user"])


async def test_foundry_asks_for_the_output_schema(client, service):
    await client.complete(activity_call())

    asked = json.loads(service.requests[0].content)["output_config"]["format"]
    assert (asked["type"], sorted(asked["schema"]["properties"])) == ("json_schema", ["judgment", "quote"])


@pytest.mark.parametrize(
    "reply", [_error(500), _error(529), _error(429), httpx2.ReadTimeout("slow"), httpx2.ConnectError("down")]
)
async def test_foundry_failed_request_is_sent_four_times_and_then_probed_once(client, service, reply):
    service.replies = [*[reply] * 4, _message()]

    with pytest.raises(ModelUnavailable):
        await client.complete(activity_call())

    assert len(service.requests) == 5


UNREADABLE = [
    pytest.param(httpx2.Response(200, html="<html>Bad gateway</html>"), id="html"),
    pytest.param(httpx2.Response(200, content=b'{"id": "msg', headers=JSON), id="cut-off-json"),
    pytest.param(httpx2.Response(200, content=b"", headers=JSON), id="empty"),
    pytest.param(httpx2.Response(200, content=b'\xff\xfe{"a":1}', headers=JSON), id="not-text"),
    pytest.param(httpx2.Response(200, json={"ok": True}), id="another-object"),
    pytest.param(httpx2.Response(200, json=[1]), id="a-list"),
    pytest.param(httpx2.Response(200, json={"content": "oops", "usage": {}}), id="string-content"),
    pytest.param(
        httpx2.Response(
            200, json={"content": [{"type": "text", "text": "{}"}], "stop_reason": "end_turn", "usage": {}}
        ),
        id="empty-usage",
    ),
    pytest.param(
        httpx2.Response(
            200,
            json={
                "content": [{"type": "text", "text": "{}"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": -1, "output_tokens": 2},
            },
        ),
        id="negative-tokens",
    ),
    pytest.param(
        httpx2.Response(
            200,
            json={"content": [{"type": "text", "text": "{}"}], "usage": {"input_tokens": 10, "output_tokens": 2}},
        ),
        id="missing-stop-reason",
    ),
    pytest.param(
        httpx2.Response(
            200,
            json={"content": ["oops"], "stop_reason": "end_turn", "usage": {"input_tokens": 10, "output_tokens": 2}},
        ),
        id="non-object-block",
    ),
    pytest.param(
        httpx2.Response(
            200,
            json={
                "content": [{"type": "text", "text": 123}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 10, "output_tokens": 2},
            },
        ),
        id="non-string-block-text",
    ),
]


@pytest.mark.parametrize("reply", UNREADABLE)
async def test_foundry_unreadable_reply_is_tried_again(client, service, reply):
    service.replies = [reply, _message()]

    result = await client.complete(activity_call())

    assert (result.parsed, result.tries) == (ACTIVITY, 2)


@pytest.mark.parametrize("reply", UNREADABLE)
async def test_foundry_that_stays_unreadable_hands_the_call_to_the_fallback(client, service, clock, reply):
    service.replies = [reply]
    fallback = ScriptedPlatform("bedrock", clock)

    result = await FailoverModelClient(client, fallback, clock=clock).complete(activity_call())

    assert (result.provider, client.breaker.state) == ("bedrock", BreakerState.OPEN)


async def test_foundry_unreadable_replies_count_toward_the_breaker(client, service):
    service.replies = [httpx2.Response(200, html="<html>Bad gateway</html>"), _message()]
    for _ in range(4):
        client.breaker.record_failure()

    with pytest.raises(BreakerOpen):
        await client.attempt(activity_call())

    assert client.breaker.state is BreakerState.OPEN


@pytest.mark.parametrize("header", ["7", " 7 "], ids=["plain", "padded"])
async def test_foundry_rate_limit_waits_as_long_as_it_states(client, service, clock, header):
    service.replies = [_error(429, **{"retry-after": header}), _message()]

    await client.complete(activity_call())

    assert clock.sleeps == [7]


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_foundry_rejected_request_is_not_repeated(client, service, status):
    service.replies = [_error(status)]

    with pytest.raises(ModelUnavailable):
        await client.complete(activity_call())

    assert len(service.requests) == 1


async def test_foundry_expired_key_opens_the_breaker(client, service):
    service.replies = [_error(401)]
    for _ in range(4):
        with pytest.raises(ModelUnavailable):
            await client.complete(activity_call())

    client.breaker.record_failure()

    assert client.breaker.state is BreakerState.OPEN


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        pytest.param(_message(stop_reason="refusal"), ModelRefused, id="refusal"),
        pytest.param(_message('{"judg', "max_tokens"), ModelTruncated, id="cut-off"),
        pytest.param(_message(None), ModelInvalidOutput, id="no-text"),
        pytest.param(_message(stop_reason="schema_enforcement_failed"), ModelInvalidOutput, id="schema"),
    ],
)
async def test_foundry_failed_read_is_raised_after_one_request(client, service, reply, error):
    service.replies = [reply]

    with pytest.raises(error):
        await client.complete(activity_call())

    assert len(service.requests) == 1


async def test_foundry_error_message_holds_neither_the_key_nor_the_body(client, service):
    service.replies = [_error(400)]

    with pytest.raises(ModelUnavailable) as caught:
        await client.complete(activity_call())

    assert not any(word in str(caught.value) for word in ("key-for-test", "secret text"))


async def test_foundry_sends_the_configured_effort_with_the_output_schema(client, service):
    call = activity_call()
    prompt = call.prompt.model_copy(update={"parameters": {"effort": "low"}})

    await client.complete(call.model_copy(update={"prompt": prompt}))

    assert json.loads(service.requests[0].content)["output_config"]["effort"] == "low"


async def test_foundry_uses_default_effort_when_prompt_omits_effort(service, clock):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(service))
    sdk = AsyncAnthropicFoundry(resource="test", api_key="key-for-test", http_client=http)
    model = FoundryModelClient(
        sdk,
        "claude-test",
        probe_call=PROBE,
        clock=clock,
        breaker_failures=5,
        probe_seconds=30,
        default_effort="xhigh",
    )
    try:
        await model.complete(activity_call())
    finally:
        await model.breaker.aclose()
        await sdk.close()

    assert json.loads(service.requests[0].content)["output_config"]["effort"] == "xhigh"


async def test_foundry_prompt_effort_overrides_default_effort(service, clock):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(service))
    sdk = AsyncAnthropicFoundry(resource="test", api_key="key-for-test", http_client=http)
    model = FoundryModelClient(
        sdk,
        "claude-test",
        probe_call=PROBE,
        clock=clock,
        breaker_failures=5,
        probe_seconds=30,
        default_effort="xhigh",
    )
    call = activity_call()
    prompt = call.prompt.model_copy(update={"parameters": {"effort": "low"}})
    try:
        await model.complete(call.model_copy(update={"prompt": prompt}))
    finally:
        await model.breaker.aclose()
        await sdk.close()

    assert json.loads(service.requests[0].content)["output_config"]["effort"] == "low"


def test_foundry_client_sets_timeout_to_150_seconds(clock):
    captured: dict[str, object] = {}

    class _SpySdk:
        # Capture with_options arguments without constructing a real HTTP client.
        def with_options(self, **kwargs):
            captured.update(kwargs)
            return self

    FoundryModelClient(_SpySdk(), "claude-test", probe_call=PROBE, clock=clock, breaker_failures=5, probe_seconds=30)

    assert captured["timeout"] == 150
