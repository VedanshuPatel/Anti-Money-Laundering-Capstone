"""The model platforms (docs/contracts.md section 5.1, ADR 0002)."""

from typing import Protocol

from aml_agent.contracts import ModelCall, ModelOutput, ModelResult


class ModelClient(Protocol):
    """Answers one model call with output validated against `call.output_model`.

    No tools are passed, the SDK's own retry is off, and nothing from another call is sent. Raises only
    `ModelUnavailable`, `ModelRefused`, `ModelTruncated`, `ModelInvalidOutput` and `RecordingMissing`. While every
    provider's breaker is open it waits instead of failing.
    """

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        """Send the call and return its validated answer."""
        ...
