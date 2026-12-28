"""Score the BP-10 judge live on 60 independently labelled claim/quote pairs.

Put pairs.json (a list of objects with id, claim and quote) together with
first.json and second.json (each {"reviewer": "name", "labels": {"pair-id": true, ...}})
in FOLDER (for example evals/quote_support_sample). True means supported.
Resolve disagreements before running the judge with
`uv run --env-file .env python -m evals.quote_support --live FOLDER`. The report excludes the source text.
"""

import argparse
import asyncio
import json
import os
from itertools import batched
from pathlib import Path
from typing import Annotated

from pydantic import StrictBool, StringConstraints, TypeAdapter

from aml_agent.agents.quote_support import QuoteJudge
from aml_agent.app import connect
from aml_agent.contracts import Citation, Contract
from aml_agent.ports import ModelClient
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.runtime.config import load_run_settings

CONFIG = Path(__file__).resolve().parents[1] / "config"


def judge_model() -> str:
    """Use the deployment named by the runtime configuration."""
    settings = load_run_settings(CONFIG / "run.toml", {"AML_RUN__NAME": "quote-eval"})
    return settings.llm.primary.model


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Pair(Contract):
    id: Text
    claim: Text
    quote: Text


class Labels(Contract):
    reviewer: Text
    labels: dict[Text, StrictBool]


def _sample(folder: Path, owner: str) -> tuple[list[Pair], dict[str, bool]]:
    pairs = TypeAdapter(list[Pair]).validate_json((folder / "pairs.json").read_bytes())
    ids = {pair.id for pair in pairs}
    if len(pairs) != 60 or len(ids) != 60 or len({(p.claim, p.quote) for p in pairs}) != 60:
        raise ValueError("Expected 60 unique pairs with distinct IDs")
    first, second = (Labels.model_validate_json((folder / name).read_bytes()) for name in ("first.json", "second.json"))
    if len({first.reviewer.casefold(), second.reviewer.casefold(), owner.casefold()}) != 3:
        raise ValueError("Two separate reviewers other than the prompt owner are required")
    if ids != first.labels.keys() or ids != second.labels.keys():
        raise ValueError("Both reviewers must label exactly the 60 input IDs")
    if first.labels != second.labels:
        raise ValueError("The reviewers disagree. Reconcile their labels before scoring.")
    if len(set(first.labels.values())) != 2:
        raise ValueError("The 60 pairs must include both supported and unsupported claims")
    return pairs, first.labels


async def evaluate(folder: Path, judge: QuoteJudge) -> dict[str, object]:
    definition = judge.prompts.load("quote_support")
    pairs, labels = _sample(folder, definition.owner)
    missed, false_positives = [], []
    for batch in batched(pairs, 10):
        citations = tuple(Citation(source_id=p.id, claim=p.claim, quote=p.quote) for p in batch)
        answer = await judge.check("quote-eval", citations)
        for pair, check in zip(batch, answer.checks, strict=True):
            if check.verdict == "supported" and not labels[pair.id]:
                missed.append(pair.id)
            elif check.verdict != "supported" and labels[pair.id]:
                false_positives.append(pair.id)
    unsupported = sum(not value for value in labels.values())
    detected = unsupported - len(missed)
    return {
        "prompt_version": definition.prompt.version,
        "prompt_hash": definition.prompt.prompt_hash,
        "pairs": len(pairs),
        "unsupported": unsupported,
        "detected": detected,
        "recall": detected / unsupported,
        "missed_ids": missed,
        "false_positives": len(false_positives),
        "false_positive_ids": false_positives,
        "passed": detected * 10 >= unsupported * 9,
    }


async def run_sample(folder: Path, *, model: ModelClient) -> dict[str, object]:
    prompts = PromptRegistry(CONFIG / "prompts")
    deployment = judge_model()
    report = await evaluate(folder, QuoteJudge(model, prompts, expected_model=deployment))
    report["model"] = deployment
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


async def _run_live(folder: Path) -> dict[str, object]:
    settings = load_run_settings(CONFIG / "run.toml", {"AML_RUN__NAME": "quote-eval"})
    async with connect(settings, os.environ) as to:
        return await run_sample(folder, model=to.model)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the 60-pair quote-support evaluation live.")
    parser.add_argument("--live", action="store_true", help="call the real model directly with no cache")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    if not args.live:
        parser.error("pass --live to call the real model on the quote-support sample")
    result = asyncio.run(_run_live(args.folder))
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
