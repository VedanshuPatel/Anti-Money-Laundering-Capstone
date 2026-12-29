"""A model on Amazon Bedrock. The SDK is real and its HTTP layer is replaced, so nothing is sent."""

import io
import json

import pytest
from botocore.awsrequest import AWSResponse
from botocore.exceptions import ClientError, ConnectTimeoutError, ReadTimeoutError

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.bedrock import BedrockModelClient, bedrock_runtime
from aml_agent.adapters.model.failover import FailoverModelClient
from aml_agent.contracts import ModelInvalidOutput, ModelRefused, ModelTruncated, ModelUnavailable
from aml_agent.resilience.breaker import BreakerState
from aml_agent.resilience.retry import BreakerOpen
from tests.contract.suites.samples import ACTIVITY, activity_call
from tests.unit.adapters.model._platform import GOOD, PROBE, ScriptedPlatform


class _Raw(io.BytesIO):
    def stream(self, **_):
        yield self.read()


def _response(status, body, **headers):
    return lambda url: AWSResponse(url, status, {"Content-Type": "application/json", **headers}, _Raw(body))


def _answer(text=GOOD, stop_reason="end_turn"):
    content = [{"reasoningContent": {"reasoningText": {"text": "thinking"}}}, {"text": text}]
    body = {
        "output": {"message": {"role": "assistant", "content": content}},
        "stopReason": stop_reason,
        "usage": {"inputTokens": 10, "outputTokens": 2, "totalTokens": 12},
        "metrics": {"latencyMs": 1},
    }
    return _response(200, json.dumps(body).encode())


def _error(status, code, **headers):
    return _response(status, b'{"message": "secret text"}', **{"x-amzn-ErrorType": code, **headers})


class Service:
    def __init__(self):
        self.replies = [_answer()]
        self.requests = []

    def __call__(self, request, **_):
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply(request.url)


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def service():
    return Service()


@pytest.fixture
async def client(service, clock, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "id-for-test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "key-for-test")
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)
    sdk = bedrock_runtime("us-east-1")
    sdk.meta.events.register("before-send.bedrock-runtime.Converse", service)
    client = BedrockModelClient(
        sdk, "us.model-test", probe_call=PROBE, clock=clock, breaker_failures=5, probe_seconds=30
    )
    yield client
    await client.breaker.aclose()


async def test_bedrock_returns_the_answer_and_its_tokens(client):
    result = await client.complete(activity_call())

    assert (result.parsed, result.provider, result.usage.output_tokens) == (ACTIVITY, "bedrock", 2)


async def test_bedrock_instructions_are_the_prompt_text_alone(client, service):
    await client.complete(activity_call())

    assert json.loads(service.requests[0].body)["system"] == [{"text": activity_call().prompt.instructions}]


async def test_bedrock_request_offers_no_tools_and_one_user_turn(client, service):
    await client.complete(activity_call())

    body = json.loads(service.requests[0].body)
    assert ("toolConfig" in body, [message["role"] for message in body["messages"]]) == (False, ["user"])


async def test_bedrock_asks_for_the_output_schema(client, service):
    await client.complete(activity_call())

    asked = json.loads(service.requests[0].body)["outputConfig"]["textFormat"]["structure"]["jsonSchema"]
    assert sorted(json.loads(asked["schema"])["properties"]) == ["judgment", "quote"]


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(_error(500, "InternalServerException"), id="500"),
        pytest.param(_error(503, "ServiceUnavailableException"), id="503"),
        pytest.param(_error(429, "ThrottlingException"), id="rate-limit"),
        pytest.param(_error(408, "ModelTimeoutException"), id="model-timeout"),
        pytest.param(ReadTimeoutError(endpoint_url="x"), id="read-timeout"),
        pytest.param(ConnectTimeoutError(endpoint_url="x"), id="connect-timeout"),
    ],
)
async def test_bedrock_failed_request_is_sent_four_times_and_then_probed_once(client, service, reply):
    service.replies = [*[reply] * 4, _answer()]

    with pytest.raises(ModelUnavailable):
        await client.complete(activity_call())

    assert len(service.requests) == 5


@pytest.mark.parametrize(
    ("status", "code"),
    [(400, "ValidationException"), (403, "ExpiredTokenException"), (404, "ResourceNotFoundException")],
)
async def test_bedrock_rejected_request_is_not_repeated(client, service, status, code):
    service.replies = [_error(status, code)]

    with pytest.raises(ModelUnavailable):
        await client.complete(activity_call())

    assert len(service.requests) == 1


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        pytest.param(_answer(stop_reason="content_filtered"), ModelRefused, id="refusal"),
        pytest.param(_answer('{"judg', "max_tokens"), ModelTruncated, id="cut-off"),
        pytest.param(_answer(stop_reason="malformed_model_output"), ModelInvalidOutput, id="malformed"),
        pytest.param(_answer("I can't help with that."), ModelInvalidOutput, id="not-json"),
    ],
)
async def test_bedrock_failed_read_is_raised_after_one_request(client, service, reply, error):
    service.replies = [reply]

    with pytest.raises(error):
        await client.complete(activity_call())

    assert len(service.requests) == 1


async def test_bedrock_error_message_holds_neither_the_key_nor_the_body(client, service):
    service.replies = [_error(400, "ValidationException")]

    with pytest.raises(ModelUnavailable) as caught:
        await client.complete(activity_call())

    assert not any(word in str(caught.value) for word in ("key-for-test", "secret text"))


async def test_bedrock_sends_the_configured_effort_with_the_output_schema(client, service):
    call = activity_call()
    prompt = call.prompt.model_copy(update={"parameters": {"effort": "low"}})

    await client.complete(call.model_copy(update={"prompt": prompt}))

    assert json.loads(service.requests[0].body)["outputConfig"]["effort"] == "low"


async def test_bedrock_kimi_uses_reasoning_effort_in_additional_fields_by_default(service, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "id-for-test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "key-for-test")
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)
    sdk = bedrock_runtime("us-east-1")
    sdk.meta.events.register("before-send.bedrock-runtime.Converse", service)
    model = BedrockModelClient(
        sdk,
        "global.moonshotai.kimi-k3.1",
        probe_call=PROBE,
        clock=FakeClock(),
        breaker_failures=5,
        probe_seconds=30,
        default_effort="max",
    )
    try:
        await model.complete(activity_call())
    finally:
        await model.breaker.aclose()
        sdk.close()

    body = json.loads(service.requests[0].body)
    assert (body.get("additionalModelRequestFields"), "effort" in body["outputConfig"]) == (
        {"reasoning_effort": "max"},
        False,
    )


async def test_bedrock_kimi_prompt_effort_overrides_default_reasoning_effort(service, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "id-for-test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "key-for-test")
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)
    sdk = bedrock_runtime("us-east-1")
    sdk.meta.events.register("before-send.bedrock-runtime.Converse", service)
    model = BedrockModelClient(
        sdk,
        "global.moonshotai.kimi-k3.1",
        probe_call=PROBE,
        clock=FakeClock(),
        breaker_failures=5,
        probe_seconds=30,
        default_effort="max",
    )
    call = activity_call()
    prompt = call.prompt.model_copy(update={"parameters": {"effort": "low"}})
    try:
        await model.complete(call.model_copy(update={"prompt": prompt}))
    finally:
        await model.breaker.aclose()
        sdk.close()

    assert json.loads(service.requests[0].body)["additionalModelRequestFields"] == {"reasoning_effort": "low"}


async def test_bedrock_non_kimi_model_sends_default_effort_in_output_config(service, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "id-for-test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "key-for-test")
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)
    sdk = bedrock_runtime("us-east-1")
    sdk.meta.events.register("before-send.bedrock-runtime.Converse", service)
    model = BedrockModelClient(
        sdk,
        "us.openai.gpt-6.2-sol",
        probe_call=PROBE,
        clock=FakeClock(),
        breaker_failures=5,
        probe_seconds=30,
        default_effort="high",
    )
    try:
        await model.complete(activity_call())
    finally:
        await model.breaker.aclose()
        sdk.close()

    body = json.loads(service.requests[0].body)
    assert (body["outputConfig"].get("effort"), "additionalModelRequestFields" in body) == ("high", False)


UNREADABLE = [
    pytest.param(_response(200, b"<html>Bad gateway</html>", **{"Content-Type": "text/html"}), id="html"),
    pytest.param(_response(200, b'{"stopReason": "end'), id="cut-off-json"),
    pytest.param(_response(200, b""), id="empty"),
    pytest.param(_response(200, b'\xff\xfe{"a":1}'), id="not-text"),
    pytest.param(_response(200, b'{"ok": true}'), id="another-object"),
    pytest.param(_response(200, b'{"stopReason": "end_turn"}'), id="missing-output-and-usage"),
    pytest.param(
        _response(
            200,
            json.dumps(
                {
                    "stopReason": "end_turn",
                    "output": {"message": {"content": [{"text": GOOD}]}},
                    "usage": {"inputTokens": "ten", "outputTokens": 2},
                }
            ).encode(),
        ),
        id="string-tokens",
    ),
    pytest.param(
        _response(
            200,
            json.dumps(
                {
                    "stopReason": "end_turn",
                    "output": {"message": {"content": [{"text": GOOD}]}},
                    "usage": {"inputTokens": -1, "outputTokens": 2},
                }
            ).encode(),
        ),
        id="negative-tokens",
    ),
    pytest.param(_response(200, b"[1]"), id="a-list"),
]


@pytest.mark.parametrize("reply", UNREADABLE)
async def test_bedrock_unreadable_reply_is_tried_again(client, service, reply):
    service.replies = [reply, _answer()]

    result = await client.complete(activity_call())

    assert (result.parsed, result.tries) == (ACTIVITY, 2)


@pytest.mark.parametrize("reply", UNREADABLE)
async def test_bedrock_that_stays_unreadable_hands_the_call_to_the_fallback(client, service, clock, reply):
    service.replies = [reply]
    fallback = ScriptedPlatform("foundry", clock)

    result = await FailoverModelClient(client, fallback, clock=clock).complete(activity_call())

    assert (result.provider, client.breaker.state) == ("foundry", BreakerState.OPEN)


async def test_bedrock_unreadable_replies_count_toward_the_breaker(client, service):
    service.replies = [_response(200, b'{"ok": true}'), _answer()]
    for _ in range(4):
        client.breaker.record_failure()

    with pytest.raises(BreakerOpen):
        await client.attempt(activity_call())

    assert client.breaker.state is BreakerState.OPEN


async def test_bedrock_rate_limit_waits_as_long_as_it_states(client, service, clock):
    service.replies = [_error(429, "ThrottlingException", **{"retry-after": "7"}), _answer()]

    await client.complete(activity_call())

    assert clock.sleeps == [7]


async def test_bedrock_long_rate_limit_moves_immediately_to_fallback(client, service, clock):
    service.replies = [_error(429, "ThrottlingException", **{"retry-after": "60"})]
    fallback = ScriptedPlatform("foundry", clock)

    result = await FailoverModelClient(client, fallback, clock=clock).complete(activity_call())

    assert (result.provider, clock.sleeps) == ("foundry", [])


async def test_bedrock_client_error_without_status_code_is_retried(client, service):
    service.replies = [ClientError({}, "Converse"), _answer()]

    result = await client.complete(activity_call())

    assert (result.parsed, result.tries) == (ACTIVITY, 2)


async def test_bedrock_rate_limit_without_headers_is_retried_after_our_own_wait(client, service, clock):
    service.replies = [ClientError({"ResponseMetadata": {"HTTPStatusCode": 429}}, "Converse"), _answer()]

    result = await client.complete(activity_call())

    assert (result.parsed, len(clock.sleeps)) == (ACTIVITY, 1)


def test_bedrock_runtime_sets_read_timeout_to_150_seconds(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "id-for-test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "key-for-test")
    sdk = bedrock_runtime("us-east-1")
    try:
        assert sdk.meta.config.read_timeout == 150
    finally:
        sdk.close()
