"""Offline unit checks for the terminal demo CLI (`python -m evals.demo`)."""

import json
from pathlib import Path

import pytest

from tests.evals._kit_service import BUILD_HALF

# ---------- parse_args ----------


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param([], id="no-mode"),
        pytest.param(["--replay", "runs/sample", "--live"], id="replay-with-live"),
        pytest.param(["--fixture", "S-07b", "--alerts", "ALR-D001"], id="fixture-with-alerts"),
    ],
)
def test_parse_args_rejects_invalid_combinations(argv: list[str]):
    from evals.demo import parse_args

    with pytest.raises(SystemExit):
        parse_args(argv)


def test_parse_args_live_without_alerts_defaults_to_first_build_half_alert():
    from evals.demo import parse_args

    args = parse_args(["--live"])

    assert args.alerts == [BUILD_HALF[0]]


def test_parse_args_live_accepts_platform_model_effort_and_alerts():
    from evals.demo import parse_args

    args = parse_args(
        [
            "--live",
            "--alerts",
            "ALR-D001",
            "ALR-D043",
            "--platform",
            "bedrock",
            "--model",
            "global.moonshotai.kimi-k3.1",
            "--effort",
            "max",
        ]
    )

    assert (args.alerts, args.platform, args.model, args.effort) == (
        ["ALR-D001", "ALR-D043"],
        "bedrock",
        "global.moonshotai.kimi-k3.1",
        "max",
    )


def test_parse_args_replay_accepts_folder_alerts_and_delay():
    from evals.demo import parse_args

    args = parse_args(["--replay", "runs/sample", "--alerts", "ALR-D001", "--delay", "0.2"])

    assert (args.replay, args.alerts, args.delay) == ("runs/sample", ["ALR-D001"], 0.2)


def test_parse_args_fixture_accepts_multiple_prefixes():
    from evals.demo import parse_args

    args = parse_args(["--fixture", "A-12a", "I-01"])

    assert args.fixture == ["A-12a", "I-01"]


# ---------- Palette ----------


def test_palette_enabled_wraps_text_with_ansi_escape():
    from evals.demo import Palette

    assert Palette(True).green("PASS") == "\x1b[92mPASS\x1b[0m"


def test_palette_disabled_returns_plain_text_and_bracketed_badge():
    from evals.demo import Palette

    palette = Palette(False)

    assert (palette.green("PASS"), palette.badge("41;97;1", "ESCALATE")) == ("PASS", "[ESCALATE]")


# ---------- replay & AlertRenderer ----------


def _write_replay_run(folder: Path, *, expected_disposition: str = "escalate") -> Path:
    traces = folder / "traces"
    traces.mkdir(parents=True)
    entries = [
        {
            "step": "alert",
            "agent": "pipeline",
            "input_source": "get_alert ALR-T001",
            "output": {
                "alert_id": "ALR-T001",
                "rule_id": "RM-07",
                "customer_id": "ENT-1",
                "account_id": "NMB-1",
                "alert_date": "2026-08-05",
                "review_date": "2026-08-10",
                "documents": [],
                "narrative": {"text": "Example referral."},
            },
        },
        {
            "step": "policy_review",
            "agent": "policy_review",
            "prompt_id": "policy_review",
            "provider": "foundry",
            "model": "claude-sonnet-5-6",
            "duration_ms": 1200,
            "usage": {"input_tokens": 500, "output_tokens": 120},
            "cost_usd": "0.0022",
        },
        {
            "step": "decision",
            "agent": "pipeline",
            "input_source": "step",
            "duration_ms": 5,
            "output": {
                "disposition": "escalate",
                "reasons": ["sanctions_exposure"],
                "failed_checks": [],
                "flags": [],
            },
        },
        {
            "step": "draft",
            "agent": "pipeline",
            "input_source": "step",
            "duration_ms": 40,
            "output": {
                "disposition": "escalate",
                "reasons": ["sanctions_exposure"],
                "policy_ids": ["POL-ALERT-2026", "POL-SCREEN-2026"],
                "flow_path": ["ENT-1", "ENT-2"],
                "beneficial_owners": ["ENT-3"],
                "screening_result": "confirmed_match",
                "adverse_media": "none",
                "citations": [],
                "follow_ups": [],
                "narrative": "Full analyst summary text.",
            },
        },
    ]
    (traces / "ALR-T001.jsonl").write_text("\n".join(json.dumps(row) for row in entries) + "\n", encoding="utf-8")
    (folder / "labels.json").write_text(
        json.dumps({"ALR-T001": {"disposition": expected_disposition, "reasons": ["sanctions_exposure"]}}),
        encoding="utf-8",
    )
    return folder


def test_replay_renders_matching_decision_and_cost_summary(tmp_path: Path, capsys):
    from evals.demo import main

    run_dir = _write_replay_run(tmp_path / "run-ok")

    code = main(["--replay", str(run_dir), "--alerts", "ALR-T001", "--no-color"])

    out = capsys.readouterr().out
    assert (code, "MATCH" in out, "Full analyst summary text." in out, "policy_review" in out) == (
        0,
        True,
        True,
        True,
    )


def test_replay_hide_llm_and_compact_omit_llm_ticker_and_narrative(tmp_path: Path, capsys):
    from evals.demo import main

    run_dir = _write_replay_run(tmp_path / "run-compact")

    main(["--replay", str(run_dir), "--alerts", "ALR-T001", "--no-color", "--hide-llm", "--compact"])

    out = capsys.readouterr().out
    assert ("Full analyst summary text." not in out, "LLM   policy_review" not in out) == (True, True)


def test_replay_marks_mismatch_against_expected_label(tmp_path: Path, capsys):
    from evals.demo import main

    run_dir = _write_replay_run(tmp_path / "run-mismatch", expected_disposition="close")

    main(["--replay", str(run_dir), "--alerts", "ALR-T001", "--no-color"])

    assert "MISMATCH" in capsys.readouterr().out


def test_replay_exits_when_traces_directory_is_missing(tmp_path: Path):
    from evals.demo import main

    with pytest.raises(SystemExit, match="No traces/ folder"):
        main(["--replay", str(tmp_path / "missing"), "--no-color"])


def test_replay_exits_when_requested_alert_is_not_in_traces(tmp_path: Path):
    from evals.demo import main

    run_dir = _write_replay_run(tmp_path / "run-missing-alert")

    with pytest.raises(SystemExit, match="ALR-NOPE"):
        main(["--replay", str(run_dir), "--alerts", "ALR-NOPE", "--no-color"])
