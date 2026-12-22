"""Build model calls with system instructions and labelled data kept separate."""

from collections.abc import Mapping

from aml_agent.contracts import DataBlock, ModelCall, ModelCallContext, ModelOutput, UntrustedText
from aml_agent.prompts.registry import PromptDefinition


def assemble_call(
    definition: PromptDefinition,
    data: Mapping[str, UntrustedText],
    context: ModelCallContext,
) -> ModelCall[ModelOutput]:
    return ModelCall[ModelOutput](
        prompt=definition.prompt,
        data=tuple(DataBlock(label=label, content=content) for label, content in data.items()),
        output_model=definition.output_model,
        context=context,
    )
