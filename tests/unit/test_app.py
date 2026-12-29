"""The composition root: the `run` and `preflight` commands load configuration first and stop on a bad one."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from evals.deployed_run import run_record

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock
from aml_agent.app import Connections, check, main, trace_sink, work_queue
from aml_agent.contracts import NO_ALERT, RunMismatch
from aml_agent.runtime.config import load_run_settings
from tests.unit.pipeline._cases import world
from tests.unit.runtime.test_config import COMPLETE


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


@pytest.mark.parametrize("command", ["run", "preflight"])
def test_command_with_valid_configuration_reaches_the_runner(tmp_path, command):
    seen = []

    code = main([command, "--config", _config(tmp_path)], environ={}, runner=lambda c, s: seen.append(c) or 0)

    assert (code, seen) == (0, [command])


def test_runner_receives_the_loaded_settings(tmp_path):
    seen = []

    main(["run", "--config", _config(tmp_path)], environ={}, runner=lambda c, s: seen.append(s.run.name) or 0)

    assert seen == ["dev-2026-12-21"]


def test_environment_given_to_main_overrides_the_file(tmp_path):
    seen = []

    main(
        ["run", "--config", _config(tmp_path)],
        environ={"AML_RUN__NAME": "holdout-1"},
        runner=lambda c, s: seen.append(s.run.name) or 0,
    )

    assert seen == ["holdout-1"]


def test_run_command_with_no_credentials_names_the_variable_and_stops(tmp_path, capsys):
    code = main(["run", "--config", _config(tmp_path)], environ={})

    assert (code, "is not set" in capsys.readouterr().err) == (2, True)


def test_command_that_ends_in_one_of_our_errors_tells_it_and_fails(tmp_path, capsys):
    def runner(command, settings):
        raise RunMismatch("run dev-1 belongs to another service_url")

    code = main(["run", "--config", _config(tmp_path)], environ={}, runner=runner)

    assert (code, capsys.readouterr().err) == (
        1,
        "aml-agent run: RunMismatch: run dev-1 belongs to another service_url\n",
    )


def test_preflight_command_with_no_credentials_names_the_variable_and_stops(tmp_path, capsys):
    code = main(["preflight", "--config", _config(tmp_path)], environ={})

    assert (code, "is not set" in capsys.readouterr().err) == (2, True)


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
    assert set(traced) == {"health", "list_alerts", "list_policies", "get_policy"}


# ---------- the run deadline (OP-36) ----------
class NeverAnswers:
    async def complete(self, call):
        await asyncio.Event().wait()


async def _ready():
    return None


async def test_run_that_reaches_its_deadline_still_writes_an_entry(tmp_path):
    environ = {"AML_RUN__DEADLINE_MINUTES": "1"}
    settings = load_run_settings(_config(tmp_path), environ=environ)

    output = await work_queue(
        settings,
        bank=FakeBankGateway(world()),
        model=NeverAnswers(),
        clock=FakeClock(),
        ready=_ready,
        breakers=(),
        runs=tmp_path,
    )

    assert [entry["disposition"] for entry in json.loads(output.read_text(encoding="utf-8"))] == ["escalate"]


# ---------- the run record (ADR 0007) ----------
async def test_run_record_holds_the_digest_of_the_image(tmp_path):
    digest = "sha256:" + "0a" * 32
    environ = {"AML_RUN__DEADLINE_MINUTES": "1", "AML_RUN__IMAGE_DIGEST": digest}
    settings = load_run_settings(_config(tmp_path), environ=environ)

    output = await work_queue(
        settings,
        bank=FakeBankGateway(world()),
        model=NeverAnswers(),
        clock=FakeClock(),
        ready=_ready,
        breakers=(),
        runs=tmp_path,
    )

    assert run_record(output.parent).image_digest == digest


# ---------- Command line with offline service adapters ----------
def test_module_entrypoint_shows_help_without_a_configuration(monkeypatch, capsys):
    import runpy
    import sys

    monkeypatch.setattr(sys, "argv", ["aml-agent", "--help"])

    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("aml_agent", run_name="__main__")

    assert (stopped.value.code, "preflight" in capsys.readouterr().out) == (0, True)


class OfflineBank(FakeBankGateway):
    """An in-process service has no network circuit breakers."""

    breakers = ()


class OfflineProviders:
    """The probe is healthy but inference goes down during the first alert."""

    breakers = ()

    def __init__(self, clock):
        from tests.unit.adapters.model._platform import ScriptedPlatform

        self.platforms = (ScriptedPlatform("foundry", clock),)

    async def complete(self, call):
        from aml_agent.contracts import ModelUnavailable

        raise ModelUnavailable("offline")


@pytest.fixture
def offline_command(tmp_path, monkeypatch):
    """Keep the CLI, preflight, journal and queue real. Only service adapters and time are local."""
    from contextlib import asynccontextmanager

    from aml_agent import app

    bank = OfflineBank(world())

    @asynccontextmanager
    async def open_bank(*args, **kwargs):
        yield bank

    @asynccontextmanager
    async def open_models(*args, clock, **kwargs):
        yield OfflineProviders(clock)

    monkeypatch.setattr(app, "open_bank_gateway", open_bank)
    monkeypatch.setattr(app, "open_model_client", open_models)
    monkeypatch.setattr(app, "SystemClock", FakeClock)
    for name in ("PROMPTS", "SETTINGS_TABLE", "RULINGS"):
        monkeypatch.setattr(app, name, getattr(app, name).resolve())
    monkeypatch.chdir(tmp_path)
    return bank


def test_preflight_reports_a_successful_model_probe(offline_command, tmp_path, capsys):
    code = main(["preflight", "--config", _config(tmp_path)], environ={})

    checks = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert (code, ["OK", "foundry"] in checks) == (0, True)


def test_a_failed_bank_check_stops_run_before_queue_work(offline_command, tmp_path):
    from aml_agent.contracts import ServiceUnavailable

    offline_command.fail_next("health", ServiceUnavailable("unreachable"))

    code = main(["run", "--config", _config(tmp_path)], environ={})

    assert (code, [call.method for call in offline_command.calls]) == (1, ["health"])


def test_run_refuses_to_finish_if_a_selected_alert_never_arrives(offline_command, tmp_path, capsys):
    settings = COMPLETE + '\n[queue]\nonly = ["ALR-OTHER"]\nstop_when_empty = true\n'

    code = main(["run", "--config", _config(tmp_path, settings)], environ={})

    assert (code, "no entry: ALR-OTHER" in capsys.readouterr().err) == (1, True)


@pytest.mark.parametrize("preflight", ["true", "false"], ids=["with-checks", "skip-checks"])
def test_run_still_submits_a_draft_if_inference_fails(offline_command, tmp_path, preflight):
    settings = COMPLETE + "\n[queue]\nstop_when_empty = true\n"

    code = main(["run", "--config", _config(tmp_path, settings)], environ={"AML_RUN__PREFLIGHT": preflight})

    output = tmp_path / "runs" / "dev-2026-12-21" / "submissions.json"
    assert (code, [item["disposition"] for item in json.loads(output.read_text())]) == (0, ["escalate"])


def test_interrupted_run_reports_the_name_needed_to_resume(offline_command, tmp_path, monkeypatch, capsys):
    from aml_agent import app

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(app, "open_model_client", interrupted)

    code = main(["run", "--config", _config(tmp_path)], environ={})

    assert (code, "resumes it: dev-2026-12-21" in capsys.readouterr().err) == (1, True)


def test_default_config_paths_are_absolute_and_independent_of_working_directory(tmp_path, monkeypatch):
    from aml_agent import app

    monkeypatch.chdir(tmp_path)

    assert all(path.is_absolute() and path.exists() for path in (app.PROMPTS, app.SETTINGS_TABLE, app.RULINGS))


async def test_work_queue_notes_other_queued_alerts_for_the_same_customer(tmp_path):
    from tests.unit.pipeline._cases import ALERT

    data = world()
    data["alerts"].append({**data["alerts"][0], "alert_id": "ALR-0002"})
    settings = load_run_settings(_config(tmp_path), environ={"AML_RUN__DEADLINE_MINUTES": "1"})

    output = await work_queue(
        settings,
        bank=FakeBankGateway(data),
        model=NeverAnswers(),
        clock=FakeClock(),
        ready=_ready,
        breakers=(),
        runs=tmp_path,
    )
    entries = {entry["alert_id"]: entry["narrative"] for entry in json.loads(output.read_text(encoding="utf-8"))}

    assert "Other queued alerts for CUST include ALR-0002." in entries[ALERT]


# ---------- the pages of a stopped run ----------
def test_pages_command_writes_both_pages_of_a_stopped_run(offline_command, tmp_path):
    settings = COMPLETE + "\n[queue]\nstop_when_empty = true\n"
    main(["run", "--config", _config(tmp_path, settings)], environ={})
    folder = tmp_path / "runs" / "dev-2026-12-21"
    written = {name: (folder / name).read_text(encoding="utf-8") for name in ("trace.html", "submissions.html")}
    for name in written:
        (folder / name).unlink()

    code = main(["pages", str(folder)], environ={})

    # Only the time of writing may differ from the pages the run left.
    again = {name: (folder / name).read_text(encoding="utf-8") for name in written}
    data = [{name: text.split('id="data">')[1] for name, text in pages.items()} for pages in (written, again)]
    assert (code, data[0] == data[1]) == (0, True)


def test_pages_command_on_a_folder_with_no_run_fails_and_creates_no_journal(tmp_path, capsys):
    code = main(["pages", str(tmp_path)], environ={})

    assert (code, "not a run folder" in capsys.readouterr().err, list(tmp_path.iterdir())) == (2, True, [])
