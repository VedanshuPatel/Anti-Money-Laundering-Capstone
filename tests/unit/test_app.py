"""The composition root: the `run` and `preflight` commands load configuration first and stop on a bad one."""

from types import SimpleNamespace

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock
from aml_agent.app import Connections, check, main, trace_sink
from aml_agent.contracts import NO_ALERT, RunMismatch
from aml_agent.runtime.config import load_run_settings
from tests.unit.pipeline._cases import world
from tests.unit.runtime.test_config import COMPLETE

ALLOWED = "--allow-unsafe-closures"


def _explode(command, settings):
    raise AssertionError("the runner must not be called")


def _config(tmp_path, text=COMPLETE):
    path = tmp_path / "run.toml"
    path.write_text(text, encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("command", ["run", "preflight"])
def test_command_with_a_missing_required_value_stops_before_anything_runs(tmp_path, capsys, command):
    path = _config(tmp_path, COMPLETE.replace('name = "dev-2026-12-21"\n', ""))

    code = main([command, "--config", path], environ={}, runner=_explode)

    assert (code, "run.name" in capsys.readouterr().err) == (2, True)


@pytest.mark.parametrize(("command", "options"), [("run", [ALLOWED]), ("preflight", [])], ids=["run", "preflight"])
def test_command_with_valid_configuration_reaches_the_runner(tmp_path, command, options):
    seen = []

    code = main([command, "--config", _config(tmp_path), *options], environ={}, runner=lambda c, s: seen.append(c) or 0)

    assert (code, seen) == (0, [command])


def test_runner_receives_the_loaded_settings(tmp_path):
    seen = []

    main(["run", ALLOWED, "--config", _config(tmp_path)], environ={}, runner=lambda c, s: seen.append(s.run.name) or 0)

    assert seen == ["dev-2026-12-21"]


def test_environment_given_to_main_overrides_the_file(tmp_path):
    seen = []

    main(
        ["run", ALLOWED, "--config", _config(tmp_path)],
        environ={"AML_RUN__NAME": "holdout-1"},
        runner=lambda c, s: seen.append(s.run.name) or 0,
    )

    assert seen == ["holdout-1"]


def test_run_command_with_no_credentials_names_the_variable_and_stops(tmp_path, capsys):
    code = main(["run", ALLOWED, "--config", _config(tmp_path)], environ={})

    assert (code, "is not set" in capsys.readouterr().err) == (2, True)


def test_command_that_ends_in_one_of_our_errors_tells_it_and_fails(tmp_path, capsys):
    def runner(command, settings):
        raise RunMismatch("run dev-1 belongs to another service_url")

    code = main(["run", ALLOWED, "--config", _config(tmp_path)], environ={}, runner=runner)

    assert (code, capsys.readouterr().err) == (
        1,
        "aml-agent run: RunMismatch: run dev-1 belongs to another service_url\n",
    )


def test_preflight_command_with_no_credentials_names_the_variable_and_stops(tmp_path, capsys):
    code = main(["preflight", "--config", _config(tmp_path)], environ={})

    assert (code, "is not set" in capsys.readouterr().err) == (2, True)


# ---------- a failed check does not stop a closure yet ----------
def test_run_without_the_permission_stops_before_anything_runs(tmp_path):
    code = main(["run", "--config", _config(tmp_path)], environ={}, runner=_explode)

    assert code == 2


def test_run_without_the_permission_names_the_option(tmp_path, capsys):
    main(["run", "--config", _config(tmp_path)], environ={}, runner=_explode)

    assert ALLOWED in capsys.readouterr().err


def test_unknown_command_exits_with_usage_error():
    with pytest.raises(SystemExit) as caught:
        main(["approve"], environ={})

    assert caught.value.code == 2


# ---------- calls outside an alert are traced too (plan §9.3) ----------
async def test_preflight_leaves_its_bank_calls_in_the_trace_of_the_run(tmp_path):
    settings = load_run_settings(_config(tmp_path), environ={})
    to = Connections(FakeBankGateway(world()), SimpleNamespace(platforms=()), FakeClock())

    await check(to, settings, runs=tmp_path)

    traced = [entry.input_source.split()[0] for entry in trace_sink(settings, tmp_path).entries(NO_ALERT)]
    assert set(traced) == {"health", "list_policies", "get_policy"}
