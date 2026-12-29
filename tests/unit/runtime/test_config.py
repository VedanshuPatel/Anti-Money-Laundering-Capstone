"""Run settings (plan §7, architecture §7): loaded once, typed, and stopped with ConfigInvalid before anything runs."""

import re
from decimal import Decimal

import pytest

from aml_agent.contracts import ConfigInvalid
from aml_agent.observability.cost import Price
from aml_agent.runtime.config import LlmPlatform, RunSettings, load_run_settings
from tests.contract._docs import REPO_ROOT

COMPLETE = """
[service]
base_url = "http://127.0.0.1:8765"

[run]
name = "dev-2026-12-21"

[llm.primary]
platform = "bedrock"
model = "model-a"

[llm.fallback]
platform = "foundry"
model = "model-b"
"""


def _write(tmp_path, text=COMPLETE):
    path = tmp_path / "run.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _without(text, line):
    assert line in text
    return text.replace(line, "")


# ---------- a complete file ----------
def test_complete_file_loads_into_typed_settings(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={})

    assert isinstance(settings, RunSettings)


def test_defaults_are_those_of_plan_section_7(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={})

    assert (
        settings.run.workers,
        settings.run.deadline_minutes,
        settings.run.preflight,
        settings.queue.poll_seconds,
        settings.queue.stop_when_empty,
        settings.queue.only,
        settings.breaker.failures,
        settings.breaker.probe_seconds,
    ) == (1, None, True, 10, False, None, 5, 30)


def test_model_platforms_load_as_their_enum(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={})

    assert (settings.llm.primary.platform, settings.llm.fallback.platform) == (LlmPlatform.BEDROCK, LlmPlatform.FOUNDRY)


def test_settings_cannot_be_changed_after_loading(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={})

    with pytest.raises(ValueError, match="frozen"):
        settings.run.workers = 4


# ---------- missing required values ----------
@pytest.mark.parametrize(
    ("line", "field"),
    [
        ('base_url = "http://127.0.0.1:8765"\n', "service.base_url"),
        ('name = "dev-2026-12-21"\n', "run.name"),
        ('model = "model-b"\n', "llm.fallback.model"),
    ],
)
def test_missing_required_value_raises_config_invalid_naming_it(tmp_path, line, field):
    with pytest.raises(ConfigInvalid, match=re.escape(field)):
        load_run_settings(_write(tmp_path, _without(COMPLETE, line)), environ={})


def test_models_not_chosen_raise_config_invalid(tmp_path):
    """`llm` has no default in code. The team's choice is in run.toml (BD-01)."""
    text = COMPLETE.split("[llm.primary]")[0]

    with pytest.raises(ConfigInvalid, match="llm"):
        load_run_settings(_write(tmp_path, text), environ={})


def test_missing_file_raises_config_invalid(tmp_path):
    with pytest.raises(ConfigInvalid, match="not found"):
        load_run_settings(tmp_path / "absent.toml", environ={})


def test_file_that_is_not_toml_raises_config_invalid(tmp_path):
    with pytest.raises(ConfigInvalid, match="not valid TOML"):
        load_run_settings(_write(tmp_path, "[service\n"), environ={})


# ---------- invalid values ----------
def test_unknown_setting_raises_config_invalid(tmp_path):
    with pytest.raises(ConfigInvalid, match=r"run.wokers"):
        load_run_settings(_write(tmp_path, COMPLETE.replace("[run]\n", "[run]\nwokers = 2\n")), environ={})


def test_run_deadline_of_zero_raises_config_invalid(tmp_path):
    with pytest.raises(ConfigInvalid, match=r"run.deadline_minutes"):
        load_run_settings(_write(tmp_path), environ={"AML_RUN__DEADLINE_MINUTES": "0"})


@pytest.mark.parametrize("workers", [0, 5])
def test_workers_outside_one_to_four_raise_config_invalid(tmp_path, workers):
    text = COMPLETE.replace("[run]\n", f"[run]\nworkers = {workers}\n")

    with pytest.raises(ConfigInvalid, match=r"run.workers"):
        load_run_settings(_write(tmp_path, text), environ={})


def test_primary_and_fallback_on_one_platform_raise_config_invalid(tmp_path):
    text = COMPLETE.replace('platform = "foundry"', 'platform = "bedrock"')

    with pytest.raises(ConfigInvalid, match="different platforms"):
        load_run_settings(_write(tmp_path, text), environ={})


def test_error_message_never_holds_the_value(tmp_path):
    text = COMPLETE.replace('platform = "foundry"', 'platform = "secret-platform-name"')

    with pytest.raises(ConfigInvalid) as caught:
        load_run_settings(_write(tmp_path, text), environ={})

    assert "secret-platform-name" not in str(caught.value)


# ---------- environment overrides ----------
def test_environment_variable_overrides_the_file(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={"AML_SERVICE__BASE_URL": "http://holdout:8765"})

    assert settings.service.base_url == "http://holdout:8765"


def test_environment_variable_can_supply_a_missing_required_value(tmp_path):
    text = _without(COMPLETE, 'name = "dev-2026-12-21"\n')

    settings = load_run_settings(_write(tmp_path, text), environ={"AML_RUN__NAME": "holdout-1"})

    assert settings.run.name == "holdout-1"


def test_environment_value_is_read_as_a_toml_value(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={"AML_RUN__WORKERS": "4", "AML_RUN__PREFLIGHT": "false"})

    assert (settings.run.workers, settings.run.preflight) == (4, False)


def test_environment_variable_reaches_a_nested_section(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={"AML_LLM__PRIMARY__MODEL": "model-c"})

    assert settings.llm.primary.model == "model-c"


def test_environment_variable_with_an_invalid_value_raises_config_invalid(tmp_path):
    with pytest.raises(ConfigInvalid, match=r"run.workers"):
        load_run_settings(_write(tmp_path), environ={"AML_RUN__WORKERS": "many"})


def test_environment_variables_without_the_section_separator_are_ignored(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={"AML_API_KEY": "not-a-setting", "HOME": "/home/x"})

    assert settings.run.name == "dev-2026-12-21"


# ---------- the committed file ----------
def test_committed_run_file_sets_four_workers():
    settings = load_run_settings(REPO_ROOT / "config" / "run.toml", environ={"AML_RUN__NAME": "test"})

    assert settings.run.workers == 4


def test_committed_run_file_configures_kimi_max_primary_and_sonnet_medium_fallback():
    settings = load_run_settings(REPO_ROOT / "config" / "run.toml", environ={"AML_RUN__NAME": "test"})

    assert (
        settings.llm.primary.platform,
        settings.llm.primary.model,
        settings.llm.primary.effort,
        settings.llm.fallback.platform,
        settings.llm.fallback.model,
        settings.llm.fallback.effort,
    ) == ("bedrock", "global.moonshotai.kimi-k3.1", "max", "foundry", "claude-sonnet-5-6", "medium")


def test_llm_effort_can_be_overridden_from_the_environment(tmp_path):
    settings = load_run_settings(_write(tmp_path), environ={"AML_LLM__PRIMARY__EFFORT": "xhigh"})

    assert settings.llm.primary.effort == "xhigh"


def test_unknown_llm_effort_is_refused(tmp_path):
    with pytest.raises(ConfigInvalid, match="effort"):
        load_run_settings(_write(tmp_path), environ={"AML_LLM__PRIMARY__EFFORT": "turbo"})


def test_committed_run_file_needs_only_a_run_name_and_the_models(tmp_path):
    from tests.contract._docs import REPO_ROOT

    environ = {
        "AML_RUN__NAME": "dev-1",
        "AML_LLM__PRIMARY__PLATFORM": "bedrock",
        "AML_LLM__PRIMARY__MODEL": "model-a",
        "AML_LLM__FALLBACK__PLATFORM": "foundry",
        "AML_LLM__FALLBACK__MODEL": "model-b",
    }

    settings = load_run_settings(REPO_ROOT / "config" / "run.toml", environ=environ)

    assert settings.service.base_url == "http://127.0.0.1:8765"


# ---------- the run name ----------
@pytest.mark.parametrize(
    "name", ["../other", "a/b", "", ".hidden", "two words"], ids=["up", "slash", "empty", "dot", "space"]
)
def test_run_name_that_can_not_name_a_folder_is_refused(tmp_path, name):
    with pytest.raises(ConfigInvalid):
        load_run_settings(_write(tmp_path), environ={"AML_RUN__NAME": name})


# ---------- prices ----------
PRICED = (
    COMPLETE
    + """
[prices."model-a"]
input_usd = 2.20
output_usd = 11
"""
)


def test_price_of_a_model_loads_as_an_exact_amount(tmp_path):
    settings = load_run_settings(_write(tmp_path, PRICED), environ={})

    assert settings.prices["model-a"].input_usd == Decimal("2.20")


def test_prices_by_platform_leave_out_a_model_with_no_price(tmp_path):
    settings = load_run_settings(_write(tmp_path, PRICED), environ={})

    assert settings.price_by_platform() == {"bedrock": Price(Decimal("2.20"), Decimal("11"))}


def test_model_changed_from_the_environment_does_not_keep_the_old_price(tmp_path):
    settings = load_run_settings(_write(tmp_path, PRICED), environ={"AML_LLM__PRIMARY__MODEL": "model-c"})

    assert settings.price_by_platform() == {}


def test_negative_price_is_refused(tmp_path):
    with pytest.raises(ConfigInvalid):
        load_run_settings(_write(tmp_path, PRICED.replace("2.20", "-1")), environ={})


def test_every_model_in_the_teams_run_settings_has_a_price():
    settings = load_run_settings(REPO_ROOT / "config" / "run.toml", environ={"AML_RUN__NAME": "x"})

    assert set(settings.price_by_platform()) == {"foundry", "bedrock"}


def test_environment_cannot_create_a_section_inside_a_scalar(tmp_path):
    environ = {"AML_RUN__NAME__SUFFIX": "test"}

    with pytest.raises(ConfigInvalid, match="not a section"):
        load_run_settings(_write(tmp_path), environ=environ)


# ---------- the image that runs (ADR 0007) ----------
def test_image_digest_is_read_from_the_environment(tmp_path):
    digest = "sha256:" + "0a" * 32

    settings = load_run_settings(_write(tmp_path), environ={"AML_RUN__IMAGE_DIGEST": digest})

    assert settings.run.image_digest == digest


@pytest.mark.parametrize("digest", ["aml-agent:0.1.0", "sha256:abc", "sha256:" + "0A" * 32])
def test_image_digest_that_is_not_a_digest_is_refused(tmp_path, digest):
    with pytest.raises(ConfigInvalid, match="image_digest"):
        load_run_settings(_write(tmp_path), environ={"AML_RUN__IMAGE_DIGEST": digest})
