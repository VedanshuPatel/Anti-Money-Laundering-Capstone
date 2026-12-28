"""A model that leaves document and article fields unstated and raises no quote or narrative objections.

It lets the whole agent run on the dev alerts with no credentials. What a real model would read is missing, so the
reasons that rest on documents or news are missing too.
"""

import json

from aml_agent.contracts import ModelResult, Usage

UNSTATED = {"value": None, "quote": None}
PROSE = {
    "reasoning": "The records support this.",
    "innocent_explanation": "An ordinary payment.",
    "assumptions": "This assumes the records are complete.",
    "next_check": "Read the file.",
    "follow_ups": [],
}


def _agree(call):
    blocks = {block.label: json.loads(block.content.text) for block in call.data}
    sentence = max(next(iter(blocks["policies"].values())).split("\n"), key=len)[:80]
    return {
        "checks": [
            {"code": verdict["code"], "view": "agree", "reason": "The records support it.", "quote": sentence}
            for verdict in blocks["decision"]["verdicts"]
        ],
        "gaps": [],
    }


def _all_supported(call):
    pairs = json.loads(call.data[0].content.text)
    return {"checks": [{"index": index, "verdict": "supported"} for index in range(len(pairs))]}


def _reading(call, *lists):
    fields = [name for name, field in call.output_model.model_fields.items() if field.is_required()]
    return {name: [] if name in lists else UNSTATED for name in fields}


ANSWERS = {
    "document_facts": lambda call: _reading(call, "invoice_numbers", "account_numbers"),
    "document_second_read": lambda call: _reading(call, "invoice_numbers", "account_numbers"),
    "article_facts": lambda call: _reading(call, "named_associates"),
    "article_second_read": lambda call: _reading(call, "named_associates"),
    "funnel_activity": lambda call: {"judgment": "unclear", "quote": ""},
    "policy_review": _agree,
    "case_writer": lambda call: PROSE,
    "quote_support": _all_supported,
    "narrative_support": lambda call: {"issues": []},
}


class SilentModel:
    def __init__(self, name="silent"):
        self.name = name
        self.calls = 0

    async def complete(self, call):
        self.calls += 1
        answer = json.dumps(ANSWERS[call.prompt.prompt_id](call))
        return ModelResult[call.output_model](
            parsed=call.output_model.model_validate_json(answer),
            provider="foundry",
            model=self.name,
            usage=Usage(input_tokens=1, output_tokens=1),
            duration_ms=0,
            tries=1,
            replayed=False,
        )
