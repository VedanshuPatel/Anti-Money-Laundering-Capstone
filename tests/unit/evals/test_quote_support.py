"""Mechanical tests of the 60-pair gate. This is not the team's human-labelled sample."""

import json

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.agents.quote_support import QuoteJudge
from aml_agent.contracts import QuoteSupport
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


async def test_report_can_be_reproduced_from_recordings_without_sending_labels(tmp_path):
    from evals.quote_support import run_sample

    def reject_all(call):
        pairs = json.loads(call.data[0].content.text)
        return QuoteSupport.model_validate(
            {"checks": [{"index": p["index"], "verdict": "contradicted"} for p in pairs]}
        )

    model = FakeModelClient({"quote_support": [reject_all] * 60})
    sample = _sample(tmp_path)
    recorded = await run_sample(sample, record_from=model)

    replayed = await run_sample(sample)
    report = json.loads((sample / "report.json").read_text())
    fields = {key for call in model.calls for pair in json.loads(call.data[0].content.text) for key in pair}

    assert (recorded == replayed == report, report["false_positives"], fields) == (
        True,
        50,
        {"index", "claim", "quote"},
    )
