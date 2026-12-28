"""Claude on Microsoft Foundry, through the Anthropic SDK (ADR 0002)."""

from collections.abc import Callable
from json import JSONDecodeError
from typing import Any

import anthropic
from anthropic import AsyncAnthropicFoundry
from anthropic.types import Message

from aml_agent.adapters.model.platform import (
    CALL_SECONDS,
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


class FoundryModelClient(PlatformModelClient):
    def __init__(
        self,
        sdk: AsyncAnthropicFoundry,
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
            "foundry",
            model,
            probe_call=probe_call,
            clock=clock,
            breaker_failures=breaker_failures,
            probe_seconds=probe_seconds,
            default_effort=default_effort,
            random=random,
        )
        self._sdk = sdk.with_options(max_retries=0, timeout=CALL_SECONDS)

    async def send(self, call: ModelCall[Any]) -> PlatformReply:
        parameters = call_parameters(call)
        output: dict[str, Any] = {"format": {"type": "json_schema", "schema": answer_schema(call.output_model)}}
        effort = parameters.effort if parameters.effort is not None else self.default_effort
        if effort is not None:
            output["effort"] = effort
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": parameters.max_tokens,
            "system": call.prompt.instructions,
            "messages": [{"role": "user", "content": [{"type": "text", "text": text} for text in user_texts(call)]}],
            "output_config": output,
        }
        try:
            message: object = await self._sdk.messages.create(**body)
        except anthropic.APIStatusError as error:
            stated = error.response.headers.get("retry-after", "").strip()
            raise rejected("foundry", error.status_code, float(stated) if stated.isdecimal() else None) from error
        except anthropic.APIError as error:
            raise RequestFailed(f"foundry: {type(error).__name__}") from error
        except (JSONDecodeError, UnicodeDecodeError) as error:
            raise RequestFailed("foundry: unreadable reply") from error
        # The SDK does not check a 200. A proxy's page comes back as text, and other JSON as a message with no fields.
        if (
            not isinstance(message, Message)
            or not isinstance(message.content, list)
            or message.usage is None
            or type(message.usage.input_tokens) is not int
            or type(message.usage.output_tokens) is not int
            or message.usage.input_tokens < 0
            or message.usage.output_tokens < 0
            or message.stop_reason is None
        ):
            raise RequestFailed("foundry: unreadable reply")

        reason = message.stop_reason
        if reason == "refusal":
            raise ModelRefused("foundry: refusal")
        if reason in ("max_tokens", "model_context_window_exceeded"):
            raise ModelTruncated(f"foundry: {reason}")
        parts: list[str] = []
        for block in message.content:
            block_type = getattr(block, "type", None)
            if not isinstance(block_type, str):
                raise RequestFailed("foundry: unreadable reply")
            if block_type == "text":
                block_text = getattr(block, "text", None)
                if not isinstance(block_text, str):
                    raise RequestFailed("foundry: unreadable reply")
                parts.append(block_text)
        text = "".join(parts)
        if reason not in ("end_turn", "stop_sequence") or not text:
            raise ModelInvalidOutput(f"foundry: no answer, stop reason {reason}")
        usage = Usage(input_tokens=message.usage.input_tokens, output_tokens=message.usage.output_tokens)
        return PlatformReply(text=text, usage=usage)
