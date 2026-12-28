"""Offline contracts for the local policy holdout bank and its scorekeeper. Never calls a live model."""

import asyncio
import json
import os
from datetime import UTC, datetime
from typing import Any

import pytest
from tools import evaluate

from aml_agent.adapters.model.bedrock import BedrockModelClient
from aml_agent.adapters.model.foundry import FoundryModelClient
from aml_agent.contracts import ConfigInvalid
from aml_agent.runtime.config import EffortLevel, LlmPlatform
from evals.policy_holdout import check, review, worlds
from tests.evals._kit_service import free_port, kit_service

# ---------- options ----------


def test_options_without_flags_cannot_pay_for_calls():
    args = check.options([])

    assert not args.live


def test_options_accept_bedrock_platform_and_model():
    args = check.options(["--live", "--platform", "bedrock", "--model", "global.moonshotai.kimi-k3.1"])

    assert (args.platform, args.model) == ("bedrock", "global.moonshotai.kimi-k3.1")


def test_options_accept_effort_with_live():
    args = check.options(["--live", "--effort", "high"])

    assert args.effort == "high"


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["--platform", "bedrock"], id="platform-without-live"),
        pytest.param(["--model", "global.moonshotai.kimi-k3.1"], id="model-without-live"),
        pytest.param(["--effort", "high"], id="effort-without-live"),
        pytest.param(["--from-run", "runs/old"], id="removed-from-run"),
    ],
)
def test_options_reject_invalid_flags(argv):
    with pytest.raises(SystemExit):
        check.options(argv)


def test_default_number_of_agent_workers_is_four():
    args = check.options([])

    assert args.workers == 4


# ---------- run metadata & preflight ----------


def test_private_run_is_outside_the_main_timing_report_glob():
    folder = check.result_folder(datetime(2026, 12, 23, 15, 45, 25))

    assert not folder.match("*-[0-9]*-[0-9]*")


def test_a_later_run_gets_a_fresh_folder():
    before = datetime(2026, 12, 23, 15, 45, 25, 1)
    after = before.replace(microsecond=2)

    assert check.result_folder(before) != check.result_folder(after)


def test_day_for_a_new_run_is_the_utc_day(tmp_path):
    start = datetime(2026, 7, 1, 3, 15, tzinfo=UTC)

    check.write_run_info(tmp_path, start, "example-model", 4)

    assert json.loads((tmp_path / "run_info.json").read_text())["search_day_utc"] == "2026-07-01"


def test_write_run_info_records_platform_when_provided(tmp_path):
    start = datetime(2026, 7, 1, 3, 15, tzinfo=UTC)

    check.write_run_info(tmp_path, start, "global.moonshotai.kimi-k3.1", 4, platform="bedrock")

    assert json.loads((tmp_path / "run_info.json").read_text())["platform"] == "bedrock"


def test_release_check_runs_in_a_separate_process_without_model_credentials():
    calls = []

    def capture(command, **kwargs):
        # Capture subprocess invocation without spawning a child Python process.
        calls.append((command, kwargs))

    check.preflight(run=capture)

    assert (calls[0][0][-1], calls[0][1]["check"], set(calls[0][1]["env"])) == (
        "evals.policy_holdout.release",
        True,
        {"PYTHONDONTWRITEBYTECODE", "UV_NO_ENV_FILE"},
    )


def test_preflight_stops_if_a_saved_vote_changes():
    def altered_report(*args, **kwargs):
        raise ValueError("session mismatch for vote")

    with pytest.raises(ValueError, match="vote"):
        check.preflight(run=altered_report)


# ---------- evaluation_settings & credentials ----------


@pytest.mark.parametrize(
    ("count", "workers", "expected"),
    [
        pytest.param(30, 10, 10, id="ten-workers"),
        pytest.param(30, 4, 4, id="four-workers"),
        pytest.param(2, 10, 2, id="capped-at-alert-count"),
    ],
)
def test_evaluation_settings_caps_workers_at_alert_count(count: int, workers: int, expected: int):
    alerts = [f"ALR-H{i:03d}" for i in range(count)]

    settings = check.evaluation_settings("holdout-run", "http://127.0.0.1:1234", alerts, workers)

    assert settings.run.workers == expected


def test_evaluation_settings_switches_primary_platform_model_and_effort():
    settings = check.evaluation_settings(
        "bedrock-run",
        "http://127.0.0.1:1234",
        ["ALR-H001"],
        1,
        platform="bedrock",
        model="global.moonshotai.kimi-k3.1",
        effort="max",
    )

    assert (
        settings.llm.primary.platform,
        settings.llm.primary.model,
        settings.llm.primary.effort,
        settings.llm.fallback.platform,
    ) == (LlmPlatform.BEDROCK, "global.moonshotai.kimi-k3.1", EffortLevel.MAX, LlmPlatform.FOUNDRY)


def test_require_credentials_exits_when_foundry_keys_are_missing():
    with pytest.raises(SystemExit, match="ANTHROPIC_FOUNDRY_API_KEY"):
        check.require_credentials(LlmPlatform.FOUNDRY, {"ANTHROPIC_FOUNDRY_RESOURCE": "res"})


def test_require_credentials_exits_when_aws_region_is_missing():
    with pytest.raises(SystemExit, match="AWS_REGION"):
        check.require_credentials(LlmPlatform.BEDROCK, {})


def test_capture_model_env_strips_foundry_credentials_from_process_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_FOUNDRY_RESOURCE", "example-res")
    monkeypatch.setenv("ANTHROPIC_FOUNDRY_API_KEY", "dummy-key")

    captured = check.capture_model_env()

    assert (captured["ANTHROPIC_FOUNDRY_RESOURCE"], captured["ANTHROPIC_FOUNDRY_API_KEY"]) == (
        "example-res",
        "dummy-key",
    )


def test_capture_model_env_removes_foundry_api_key_from_os_environ(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_FOUNDRY_API_KEY", "dummy-key")

    check.capture_model_env()

    assert "ANTHROPIC_FOUNDRY_API_KEY" not in os.environ


# ---------- open_primary_model ----------


class _ClosableSyncSdk:
    """Stub AWS Bedrock runtime SDK that records close() without contacting AWS."""

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _ClosableAsyncSdk:
    """Stub Foundry SDK that records async close() without contacting Foundry."""

    def __init__(self) -> None:
        self.closed = False

    def with_options(self, **_: Any) -> "_ClosableAsyncSdk":
        return self

    async def close(self) -> None:
        self.closed = True


def test_open_primary_model_bedrock_returns_bedrock_client():
    settings = check.evaluation_settings(
        "bedrock-client",
        "http://127.0.0.1:1234",
        ["ALR-H001"],
        1,
        platform="bedrock",
        model="global.moonshotai.kimi-k3.1",
    )
    sdk = _ClosableSyncSdk()

    async def _run() -> tuple[type, str]:
        # Replace only the boto3 SDK factory so BedrockModelClient and its breaker run for real.
        async with check.open_primary_model(
            settings, {"AWS_REGION": "us-east-1"}, bedrock_factory=lambda _region: sdk
        ) as client:
            return type(client), client.model

    assert asyncio.run(_run()) == (BedrockModelClient, "global.moonshotai.kimi-k3.1")


def test_open_primary_model_bedrock_closes_sdk_on_exit():
    settings = check.evaluation_settings(
        "bedrock-close",
        "http://127.0.0.1:1234",
        ["ALR-H001"],
        1,
        platform="bedrock",
        model="global.moonshotai.kimi-k3.1",
    )
    sdk = _ClosableSyncSdk()

    async def _run() -> None:
        async with check.open_primary_model(settings, {"AWS_REGION": "us-east-1"}, bedrock_factory=lambda _region: sdk):
            pass

    asyncio.run(_run())

    assert sdk.closed


def test_open_primary_model_bedrock_without_region_raises_config_invalid():
    settings = check.evaluation_settings(
        "bedrock-no-region",
        "http://127.0.0.1:1234",
        ["ALR-H001"],
        1,
        platform="bedrock",
        model="global.moonshotai.kimi-k3.1",
    )

    async def _run() -> None:
        async with check.open_primary_model(settings, {}, bedrock_factory=lambda _region: _ClosableSyncSdk()):
            pass

    with pytest.raises(ConfigInvalid, match="AWS_REGION"):
        asyncio.run(_run())


def test_open_primary_model_foundry_returns_foundry_client():
    settings = check.evaluation_settings("foundry-client", "http://127.0.0.1:1234", ["ALR-H001"], 1, platform="foundry")
    sdk = _ClosableAsyncSdk()
    foundry_env = {"ANTHROPIC_FOUNDRY_RESOURCE": "example-res", "ANTHROPIC_FOUNDRY_API_KEY": "dummy-key"}

    async def _run() -> tuple[type, str]:
        # Replace only the Anthropic Foundry SDK so FoundryModelClient and its breaker run for real.
        async with check.open_primary_model(
            settings, foundry_env, foundry_factory=lambda _resource, _key: sdk
        ) as client:
            return type(client), client.model

    assert asyncio.run(_run()) == (FoundryModelClient, settings.llm.primary.model)


def test_open_primary_model_foundry_closes_sdk_on_exit():
    settings = check.evaluation_settings("foundry-close", "http://127.0.0.1:1234", ["ALR-H001"], 1, platform="foundry")
    sdk = _ClosableAsyncSdk()
    foundry_env = {"ANTHROPIC_FOUNDRY_RESOURCE": "example-res", "ANTHROPIC_FOUNDRY_API_KEY": "dummy-key"}

    async def _run() -> None:
        async with check.open_primary_model(settings, foundry_env, foundry_factory=lambda _resource, _key: sdk):
            pass

    asyncio.run(_run())

    assert sdk.closed


# ---------- slow bank & scorer controls ----------


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("mock_policy_bank")
    # Exercise all input shapes, including potential reserves, without using any CLI verdict.
    cases = worlds.build()
    world = worlds.combine(cases)
    for sub in ("private", "data"):
        (root / sub).mkdir()
    (root / "data/dataset.json").write_text(json.dumps(world))
    (root / "private/labels.json").write_text(json.dumps({c.aid: c.label for c in cases}))
    return root


@pytest.fixture(scope="module")
def bank(demo):
    with kit_service(demo / "data", demo / "service.sqlite", free_port()) as url:
        yield url


@pytest.mark.slow
@pytest.mark.eval
@pytest.mark.asyncio
async def test_real_bank_returns_the_same_queue_and_order_as_the_private_challenge(bank):
    expected = sorted(c.aid for c in worlds.build())

    ids = await check.read_queue(bank, expected=len(expected))

    assert ids == expected


@pytest.mark.slow
@pytest.mark.eval
@pytest.mark.asyncio
async def test_unexpected_queue_size_stops_before_the_agent_can_start(bank):
    with pytest.raises(ValueError, match="30"):
        await check.read_queue(bank, expected=30)


def scoring_control(row, world, key):
    # Use the label itself only as a positive control for the unmodified scorer in a disposable folder.
    citations = []
    for group in key["evidence_groups"]:
        source = group[0]
        text = evaluate.source_text(world, row, source)
        citations.append({"source_id": source, "claim": "Scorer wiring check", "quote": text.strip()[:50]})
    return {
        "alert_id": row["alert_id"],
        **{field: key[field] for field in review.FIELDS},
        "citations": citations,
        "follow_ups": [
            {"reason": reason, "question": "Please verify the underlying records."} for reason in key["reasons"]
        ],
        "narrative": "A scoring control for the API, never a real submission. " * 4,
    }


@pytest.mark.slow
@pytest.mark.eval
def test_checker_accepts_the_control_for_every_candidate(demo, tmp_path):
    world = json.loads((demo / "data/dataset.json").read_text())
    key = json.loads((demo / "private/labels.json").read_text())
    controls = [scoring_control(a, world, key[a["alert_id"]]) for a in world["alerts"]]
    (tmp_path / "submissions.json").write_text(json.dumps(controls))

    check.score(demo, tmp_path)
    report = json.loads((tmp_path / "report.json").read_text())

    assert report["metrics"]["alert_pass_rate"] == 1.0


@pytest.mark.slow
@pytest.mark.eval
def test_checker_cannot_shrink_the_denominator_to_submitted_cases(demo, tmp_path):
    (tmp_path / "submissions.json").write_text("[]")

    check.score(demo, tmp_path)
    report = json.loads((tmp_path / "report.json").read_text())

    assert (report["alerts"], report["submitted"], report["metrics"]["alert_pass_rate"]) == (54, 0, 0)
