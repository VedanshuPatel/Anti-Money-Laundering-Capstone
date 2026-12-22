"""Build model calls with system instructions and labelled data kept separate."""

from collections.abc import Mapping
from typing import TypedDict

from aml_agent.contracts import DataBlock, GuardrailViolation, ModelCall, ModelCallContext, ModelOutput, UntrustedText
from aml_agent.prompts.registry import PromptDefinition


def assemble_call(
    definition: PromptDefinition,
    data: Mapping[str, object],
    context: ModelCallContext,
) -> ModelCall[ModelOutput]:
    blocks: list[DataBlock] = []
    for label, content in data.items():
        if label not in definition.allowed_fields:
            raise GuardrailViolation("Data field is outside the prompt allowlist")
        if not isinstance(content, UntrustedText):
            raise GuardrailViolation(f"Expected UntrustedText for {label}")
        blocks.append(DataBlock(label=label, content=content))
    return ModelCall[ModelOutput](
        prompt=definition.prompt,
        data=tuple(blocks),
        output_model=definition.output_model,
        context=context,
    )


class PromptTraceFields(TypedDict):
    prompt_id: str
    prompt_version: str
    prompt_hash: str


def prompt_trace_fields[OutputT: ModelOutput](call: ModelCall[OutputT]) -> PromptTraceFields:
    """Fields to pass to TraceEntry when recording this model call."""
    return {
        "prompt_id": call.prompt.prompt_id,
        "prompt_version": call.prompt.version,
        "prompt_hash": call.prompt.prompt_hash,
    }
