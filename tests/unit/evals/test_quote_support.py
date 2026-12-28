"""Mechanical tests of the 60-pair gate. This is not the team's human-labelled sample."""

import json
from pathlib import Path

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.agents.quote_support import QuoteJudge
from aml_agent.contracts import ConfigInvalid, QuoteSupport
from tests.unit.agents._writing import PROMPTS


def _sample(tmp_path, count=60, second="B", disagree=False):
    pairs = [
        {"id": str(i), "claim": f"Claim number {i}.", "quote": f"Example passage number {i}."} for i in range(count)
    ]
    gold = {p["id"]: int(p["id"]) >= 10 for p in pairs}
    for name, data in (
        ("pairs", pairs),
        ("first", {"reviewer": "A", "labels": gold}),
        ("second", {"reviewer": second, "labels": {**gold, "0": disagree}}),
    ):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))
    return tmp_path


@pytest.mark.parametrize(("found", "passes"), [(8, False), (9, True), (10, True)], ids=["below", "at", "above"])
async def test_recall_counts_only_the_unsupported_pairs(tmp_path, found, passes):
    from evals.quote_support import evaluate

    def scripted(call):
        pairs = json.loads(call.data[0].content.text)
        return QuoteSupport.model_validate(
            {
                "checks": [
                    {
                        "index": p["index"],
                        "verdict": "insufficient" if int(p["claim"].split()[-1][:-1]) < found else "supported",
                    }
                    for p in pairs
                ]
            }
        )

    model = FakeModelClient({"quote_support": [scripted] * 60})

    report = await evaluate(_sample(tmp_path), QuoteJudge(model, PROMPTS))

    assert (report["unsupported"], report["detected"], report["passed"]) == (10, found, passes)


@pytest.mark.parametrize(
    "options",
    [{"count": 59}, {"second": "A"}, {"second": " Jihyung "}, {"disagree": True}],
    ids=["incomplete", "same-person", "prompt-owner", "disagreement"],
)
async def test_invalid_labels_stop_before_the_judge_runs(tmp_path, options):
    from evals.quote_support import evaluate

    sample = _sample(tmp_path, **options)

    with pytest.raises(ValueError, match=r"60|reviewers|disagree"):
        await evaluate(sample, QuoteJudge(FakeModelClient({}), PROMPTS))


def _reject_all(call):
    pairs = json.loads(call.data[0].content.text)
    return QuoteSupport.model_validate({"checks": [{"index": p["index"], "verdict": "contradicted"} for p in pairs]})


class _RecordingClient(FakeModelClient):
    def __init__(self, model):
        super().__init__({"quote_support": [_reject_all] * 6})
        self.model = model

    async def complete(self, call):
        answer = await super().complete(call)
        return answer.model_copy(update={"provider": "foundry", "model": self.model})


async def test_calibration_rejects_an_answer_from_a_different_model(tmp_path):
    from evals.quote_support import run_sample

    sample = _sample(tmp_path)
    wrong = _RecordingClient("claude-opus-5-5")

    with pytest.raises(ConfigInvalid, match="model"):
        await run_sample(sample, model=wrong)


async def test_report_is_saved_without_sending_labels(tmp_path):
    from evals.quote_support import judge_model, run_sample

    model = _RecordingClient(judge_model())
    sample = _sample(tmp_path)

    saved = await run_sample(sample, model=model)
    report = json.loads((sample / "report.json").read_text())
    fields = {key for call in model.calls for pair in json.loads(call.data[0].content.text) for key in pair}

    assert (saved == report, report["model"], report["false_positives"], fields) == (
        True,
        model.model,
        50,
        {"index", "claim", "quote"},
    )


def test_quote_support_main_without_live_exits_with_code_2(tmp_path):
    from evals.quote_support import main

    with pytest.raises(SystemExit) as stopped:
        main([str(tmp_path)])

    assert stopped.value.code == 2


def test_sample_loads_committed_quote_support_pairs():
    from evals.quote_support import _sample

    sample_dir = Path(__file__).resolve().parents[3] / "evals" / "quote_support_sample"
    owner = PROMPTS.load("quote_support").owner

    pairs, _ = _sample(sample_dir, owner)

    assert len(pairs) == 60
