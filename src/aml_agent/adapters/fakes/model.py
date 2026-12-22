"""A model client that gives the answers a test supplies, prompt by prompt, in order."""

from collections import deque
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from aml_agent.contracts import (
    ModelCall,
    ModelError,
    ModelInvalidOutput,
    ModelOutput,
    ModelResult,
    RecordingMissing,
    Usage,
)

type Answer = ModelOutput | ModelError | Callable[[ModelCall[Any]], ModelOutput]
"""An output to return, an error to raise, or a function of the call that returns an output."""


class FakeModelClient:
    """Answers are keyed by prompt ID. Each call takes the next one. `calls` records every call made."""

    def __init__(self, answers: Mapping[str, Iterable[Answer]]) -> None:
        self._answers = {prompt_id: deque(queue) for prompt_id, queue in answers.items()}
        self.calls: list[ModelCall[Any]] = []

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        self.calls.append(call)
        prompt_id = call.prompt.prompt_id
        queue = self._answers.get(prompt_id)
        if not queue:
            raise RecordingMissing(f"no answer left for prompt {prompt_id}")
        answer = queue.popleft()
        if isinstance(answer, ModelError):
            raise answer
        output = answer if isinstance(answer, ModelOutput) else answer(call)
        if not isinstance(output, call.output_model):
            raise ModelInvalidOutput(
                f"the answer for prompt {prompt_id} is {type(output).__name__}, not {call.output_model.__name__}"
            )
        return ModelResult[OutputT](
            parsed=output,
            provider="fake",
            model="fake",
            usage=Usage(input_tokens=0, output_tokens=0),
            duration_ms=0,
            tries=1,
            replayed=False,
        )
