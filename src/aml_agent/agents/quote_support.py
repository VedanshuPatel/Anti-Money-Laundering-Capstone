"""Plan §8, check 6. Judge the meaning of citations after code has checked their sources."""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from aml_agent.contracts import (
    Citation,
    ConfigInvalid,
    GuardrailViolation,
    ModelCallContext,
    ModelInvalidOutput,
    ModelRefused,
    ModelTruncated,
    QuoteSupport,
    Step,
    UntrustedText,
)
from aml_agent.ports import ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry


@dataclass(frozen=True)
class QuoteJudge:
    model: ModelClient
    prompts: PromptRegistry
    expected_model: str | None = None

    async def check(self, alert_id: str, citations: Sequence[Citation]) -> QuoteSupport:
        """Return a verdict for each pair. Only the reviewer can pass or reject the draft."""
        if not citations:
            raise GuardrailViolation("Quote support requires citations")
        definition = self.prompts.load("quote_support")
        if definition.output_model is not QuoteSupport:
            raise ConfigInvalid("Expected QuoteSupport")

        pairs = [{"index": i, "claim": c.claim, "quote": c.quote} for i, c in enumerate(citations)]
        call = assemble_call(
            definition,
            {"pairs": UntrustedText(text=json.dumps(pairs, ensure_ascii=False), source_id=alert_id)},
            ModelCallContext(alert_id=alert_id, step=Step.DRAFT, agent="quote_support"),
        )

        async def read() -> QuoteSupport:
            response = await self.model.complete(call)
            if self.expected_model is not None and response.model != self.expected_model:
                raise ConfigInvalid(f"Expected judge model {self.expected_model}, got {response.model}")
            answer = response.parsed
            if not isinstance(answer, QuoteSupport):
                raise ConfigInvalid("Unexpected quote support output")
            if [check.index for check in answer.checks] != list(range(len(pairs))):
                raise ModelInvalidOutput("Expected one check per citation in input order")
            return answer

        try:
            return await read()
        except (ModelInvalidOutput, ModelRefused, ModelTruncated):
            return await read()
