"""Any model on Amazon Bedrock, through the Converse API, so the model is a setting and not code (ADR 0002)."""

import asyncio
import json
from collections.abc import Callable, Mapping
from typing import Any

import boto3  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

from aml_agent.adapters.model.platform import (
    CALL_SECONDS,
    CONNECT_SECONDS,
    PlatformModelClient,
    PlatformReply,
    answer_schema,
    call_parameters,
    rejected,
    user_texts,
)
from aml_agent.contracts import ModelCall, ModelInvalidOutput, ModelRefused, ModelTruncated, Usage
from aml_agent.ports import Clock
from aml_agent.resilience.retry import RequestFailed


def bedrock_runtime(region: str) -> Any:
    """The AWS client, with its own retries off. It finds its credentials in the environment."""
    config = Config(
        retries={"total_max_attempts": 1, "mode": "standard"},
        connect_timeout=CONNECT_SECONDS,
        read_timeout=CALL_SECONDS,
    )
    return boto3.client("bedrock-runtime", region_name=region, config=config)


class BedrockModelClient(PlatformModelClient):
    def __init__(
        self,
        sdk: Any,
        model: str,
        *,
        probe_call: ModelCall[Any],
        clock: Clock,
        breaker_failures: int,
        probe_seconds: float,
        default_effort: str | None = None,
        random: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(
            "bedrock",
            model,
            probe_call=probe_call,
            clock=clock,
            breaker_failures=breaker_failures,
            probe_seconds=probe_seconds,
            default_effort=default_effort,
            random=random,
        )
        self._sdk = sdk

    async def send(self, call: ModelCall[Any]) -> PlatformReply:
        parameters = call_parameters(call)
        schema = {"name": call.output_model.__name__, "schema": json.dumps(answer_schema(call.output_model))}
        output: dict[str, Any] = {"textFormat": {"type": "json_schema", "structure": {"jsonSchema": schema}}}
        effort = parameters.effort if parameters.effort is not None else self.default_effort
        uses_kimi_reasoning = "kimi" in self.model.casefold() or "moonshotai" in self.model.casefold()
        if effort is not None and not uses_kimi_reasoning:
            output["effort"] = effort
        body: dict[str, Any] = {
            "modelId": self.model,
            "system": [{"text": call.prompt.instructions}],
            "messages": [{"role": "user", "content": [{"text": text} for text in user_texts(call)]}],
            "inferenceConfig": {"maxTokens": parameters.max_tokens},
            "outputConfig": output,
        }
        if effort is not None and uses_kimi_reasoning:
            body["additionalModelRequestFields"] = {"reasoning_effort": effort}
        try:
            # The AWS SDK blocks, so it runs in a thread and the other alerts carry on.
            reply: object = await asyncio.to_thread(self._sdk.converse, **body)
        except ClientError as error:
            raise _client_error(error) from error
        except (BotoCoreError, UnicodeDecodeError, AttributeError, TypeError, ValueError) as error:
            raise RequestFailed(f"bedrock: {type(error).__name__}") from error
        return _parse_reply(reply)


def _client_error(error: ClientError) -> RequestFailed:
    metadata = error.response.get("ResponseMetadata")
    status = metadata.get("HTTPStatusCode") if isinstance(metadata, Mapping) else None
    if type(status) is not int:
        return RequestFailed("bedrock: unreadable error")
    headers = metadata.get("HTTPHeaders")
    stated = ""
    if isinstance(headers, Mapping):
        stated = next((str(v).strip() for k, v in headers.items() if str(k).casefold() == "retry-after"), "")
    return rejected("bedrock", status, float(stated) if stated.isdecimal() else None)


def _parse_reply(reply: object) -> PlatformReply:
    if not isinstance(reply, Mapping) or not isinstance(reason := reply.get("stopReason"), str):
        raise RequestFailed("bedrock: unreadable reply")
    if reason in ("content_filtered", "guardrail_intervened"):
        raise ModelRefused(f"bedrock: {reason}")
    if reason in ("max_tokens", "model_context_window_exceeded"):
        raise ModelTruncated(f"bedrock: {reason}")
    output = reply.get("output")
    message = output.get("message") if isinstance(output, Mapping) else None
    content = message.get("content") if isinstance(message, Mapping) else None
    usage_raw = reply.get("usage")
    input_tokens = usage_raw.get("inputTokens") if isinstance(usage_raw, Mapping) else None
    output_tokens = usage_raw.get("outputTokens") if isinstance(usage_raw, Mapping) else None
    if (
        not isinstance(content, list)
        or type(input_tokens) is not int
        or type(output_tokens) is not int
        or input_tokens < 0
        or output_tokens < 0
    ):
        raise RequestFailed("bedrock: unreadable reply")
    text = "".join(
        block["text"] for block in content if isinstance(block, Mapping) and isinstance(block.get("text"), str)
    )
    if reason not in ("end_turn", "stop_sequence") or not text:
        raise ModelInvalidOutput(f"bedrock: no answer, stop reason {reason}")
    return PlatformReply(text=text, usage=Usage(input_tokens=input_tokens, output_tokens=output_tokens))
