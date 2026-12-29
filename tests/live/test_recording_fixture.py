"""Verify that the live recording fixture routes each deployment to its configured platform."""

from pathlib import Path

from aml_agent.runtime.config import LlmPlatform, load_run_settings

CONFIG = Path(__file__).resolve().parents[2] / "config"


def _settings():
    return load_run_settings(CONFIG / "run.toml", {"AML_RUN__NAME": "prompt-recordings"})


def test_resolve_recording_target_matches_configured_primary_platform():
    from tests.live.conftest import resolve_recording_target

    settings = _settings()
    primary = settings.llm.primary

    target = resolve_recording_target(settings, primary.model)

    assert target == (primary.platform, primary.model, primary.effort)


def test_resolve_recording_target_defaults_to_foundry_when_deployment_is_none():
    from tests.live.conftest import resolve_recording_target

    settings = _settings()
    foundry = next(
        choice for choice in (settings.llm.primary, settings.llm.fallback) if choice.platform is LlmPlatform.FOUNDRY
    )

    target = resolve_recording_target(settings, None)

    assert target == (LlmPlatform.FOUNDRY, foundry.model, foundry.effort)


def test_resolve_recording_target_routes_custom_override_to_foundry():
    from tests.live.conftest import resolve_recording_target

    settings = _settings()
    foundry = next(
        choice for choice in (settings.llm.primary, settings.llm.fallback) if choice.platform is LlmPlatform.FOUNDRY
    )

    target = resolve_recording_target(settings, "custom-foundry-deployment")

    assert target == (LlmPlatform.FOUNDRY, "custom-foundry-deployment", foundry.effort)
