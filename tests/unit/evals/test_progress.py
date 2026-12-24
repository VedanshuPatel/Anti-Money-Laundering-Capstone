"""Unit tests for tqdm progress bars in evals.build_half and evals.fixtures."""

import logging
import tomllib
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from evals.fixtures import __main__ as fixtures_cli
from evals.fixtures import harness as fixtures_harness

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock
from aml_agent.app import Connections
from aml_agent.resilience.failure import RequestFailed
from aml_agent.runtime.preflight import Check
from aml_agent.runtime.preflight import Result as CheckResult
from evals import build_half
from tests.contract._docs import REPO_ROOT
from tests.unit.pipeline._cases import world

ALERT_LOGGER_NAME = "aml_agent.app"
DRAFT_LOG_MSG = "%d of %d alerts have a draft"


class _SpyBar:
    """In-memory tqdm stand-in that records bar creation and update calls without terminal I/O."""

    def __init__(self, *, total: int, desc: str, unit: str, dynamic_ncols: bool) -> None:
        self.total = total
        self.desc = desc
        self.unit = unit
        self.dynamic_ncols = dynamic_ncols
        self.updates = 0
        self.closed = False

    def update(self, n: int = 1) -> None:
        self.updates += n

    def __enter__(self) -> "_SpyBar":
        return self

    def __exit__(self, *_: object) -> None:
        self.closed = True


def _install_spy_bar(monkeypatch: pytest.MonkeyPatch) -> list[_SpyBar]:
    """Replace tqdm and its logging redirect on build_half so unit tests avoid ANSI stderr output."""
    bars: list[_SpyBar] = []

    def _make_bar(*, total: int, desc: str, unit: str, dynamic_ncols: bool) -> _SpyBar:
        bar = _SpyBar(total=total, desc=desc, unit=unit, dynamic_ncols=dynamic_ncols)
        bars.append(bar)
        return bar

    @contextmanager
    def _noop_redirect():
        yield

    monkeypatch.setattr(build_half, "tqdm", _make_bar)
    monkeypatch.setattr(build_half, "logging_redirect_tqdm", _noop_redirect)
    return bars


def _explode_bar(*_: object, **__: object) -> _SpyBar:
    # Disabled or empty progress scopes must return before instantiating tqdm.
    raise AssertionError("tqdm should not be instantiated")


async def _failing_platform_attempt(call: object) -> None:
    raise RequestFailed("HTTP 401")


def _connections_with_no_model() -> Connections:
    """Bank service answers, while both model platforms fail preflight."""
    platforms = tuple(
        SimpleNamespace(provider=name, attempt=_failing_platform_attempt) for name in ("foundry", "bedrock")
    )
    return Connections(FakeBankGateway(world()), SimpleNamespace(platforms=platforms, breakers=()), FakeClock())


# ---------- alert_progress ----------


def test_alert_progress_advances_once_per_draft_log(monkeypatch: pytest.MonkeyPatch) -> None:
    bars = _install_spy_bar(monkeypatch)
    logger = logging.getLogger(ALERT_LOGGER_NAME)

    with build_half.alert_progress(3, "Dev Build"):
        logger.info(DRAFT_LOG_MSG, 1, 3)
        logger.info(DRAFT_LOG_MSG, 2, 3)

    assert bars[0].updates == 2


def test_alert_progress_sets_total_and_title(monkeypatch: pytest.MonkeyPatch) -> None:
    bars = _install_spy_bar(monkeypatch)

    with build_half.alert_progress(43, "Live Fixtures"):
        pass

    assert (bars[0].total, bars[0].desc, bars[0].unit) == (43, "Live Fixtures", "alert")


def test_alert_progress_ignores_unrelated_log_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    bars = _install_spy_bar(monkeypatch)
    logger = logging.getLogger(ALERT_LOGGER_NAME)

    with build_half.alert_progress(3, "Dev Build"):
        logger.info("other notice %d", 1)

    assert bars[0].updates == 0


def test_alert_progress_suppresses_draft_log_from_propagating(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _install_spy_bar(monkeypatch)
    logger = logging.getLogger(ALERT_LOGGER_NAME)

    with caplog.at_level(logging.INFO, logger=ALERT_LOGGER_NAME), build_half.alert_progress(2, "Fixtures"):
        logger.info(DRAFT_LOG_MSG, 1, 2)
        logger.info("keep this message")

    assert [record.getMessage() for record in caplog.records] == ["keep this message"]


def test_alert_progress_restores_logger_level_after_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_spy_bar(monkeypatch)
    logger = logging.getLogger(ALERT_LOGGER_NAME)
    previous_level = logger.level
    logger.setLevel(logging.WARNING)
    try:
        with pytest.raises(RuntimeError, match="boom"), build_half.alert_progress(2, "Dev Build"):
            raise RuntimeError("boom")

        assert logger.level == logging.WARNING
    finally:
        logger.setLevel(previous_level)


def test_alert_progress_removes_filter_after_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_spy_bar(monkeypatch)
    logger = logging.getLogger(ALERT_LOGGER_NAME)
    initial_filters = list(logger.filters)

    with pytest.raises(RuntimeError, match="boom"), build_half.alert_progress(2, "Dev Build"):
        raise RuntimeError("boom")

    assert logger.filters == initial_filters


def test_alert_progress_disabled_skips_bar_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_half, "tqdm", _explode_bar)

    with build_half.alert_progress(5, "Dev Build", enabled=False):
        ran = True

    assert ran


def test_alert_progress_zero_total_skips_bar_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_half, "tqdm", _explode_bar)

    with build_half.alert_progress(0, "Dev Build"):
        ran = True

    assert ran


# ---------- build_half progress wiring ----------


async def test_run_live_wraps_execution_in_alert_progress(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    seen: list[tuple[int, str, bool]] = []

    @contextmanager
    def _spy_progress(total: int, title: str, *, enabled: bool = True):
        # Record how run_live configures alert_progress without touching real logging or terminal I/O.
        seen.append((total, title, enabled))
        yield

    async def _passing_check(*_: object, **__: object) -> list[Check]:
        return [Check("bank service", CheckResult.OK, "ok")]

    async def _noop_run(*_: object, **__: object) -> None:
        pass

    monkeypatch.setattr(build_half, "alert_progress", _spy_progress)
    monkeypatch.setattr(build_half, "check", _passing_check)
    monkeypatch.setattr(build_half, "print_checks", lambda _checks: None)
    monkeypatch.setattr(build_half, "run", _noop_run)
    settings = build_half.settings_for("live", "http://127.0.0.1:9", ["ALR-1", "ALR-2"], workers=1)
    to = SimpleNamespace(model=SimpleNamespace(breakers=()))

    await build_half.run_live(to, settings, runs=tmp_path, progress_title="Dev Build")

    assert seen == [(2, "Dev Build", True)]


async def test_run_live_skips_progress_when_preflight_fails(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    seen: list[tuple[int, str, bool]] = []

    @contextmanager
    def _spy_progress(total: int, title: str, *, enabled: bool = True):
        seen.append((total, title, enabled))
        yield

    monkeypatch.setattr(build_half, "alert_progress", _spy_progress)
    settings = build_half.settings_for("down", "http://127.0.0.1:9", ["ALR-1"], workers=1)

    await build_half.run_live(_connections_with_no_model(), settings, runs=tmp_path, progress_title="Dev Build")

    assert seen == []


def test_build_half_main_passes_progress_title_to_live_run(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    captured: list[str | None] = []

    @contextmanager
    def _fake_service(*_: object, **__: object):
        # Avoid spawning a local HTTP server when testing CLI wiring only.
        yield "http://127.0.0.1:9"

    async def _spy_run_live(_settings: object, *, progress_title: str | None = None) -> bool:
        # Return False after recording the title so main stops before scoring or printing paths under ROOT.
        captured.append(progress_title)
        return False

    monkeypatch.setattr(build_half, "RUNS", tmp_path)
    monkeypatch.setattr(build_half, "kit_service", _fake_service)
    monkeypatch.setattr(build_half, "_run_live", _spy_run_live)

    build_half.main(["--live", "--alerts", "2"])

    assert captured == ["Dev Build"]


# ---------- fixtures progress wiring ----------


def test_fixtures_main_live_passes_progress_title(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    captured: list[str | None] = []

    async def _spy_live(_book, _chosen, *, folder, progress_title: str | None = None):
        # Capture the progress title wired by the CLI without running the agent or model SDKs.
        captured.append(progress_title)
        return []

    monkeypatch.setattr(fixtures_cli, "RUNS", tmp_path)
    monkeypatch.setattr(fixtures_cli, "run_live_fixtures", _spy_live)

    fixtures_cli.main(["--live", "--only", "A-00"])

    assert captured == ["Live Fixtures"]


def test_fixtures_main_offline_passes_progress_title(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    captured: list[str | None] = []

    async def _spy_offline(_book, _chosen, *, folder, reader, progress_title: str | None = None):
        captured.append(progress_title)
        return []

    monkeypatch.setattr(fixtures_cli, "ROOT", tmp_path)
    monkeypatch.setattr(fixtures_cli, "RUNS", tmp_path)
    monkeypatch.setattr(fixtures_cli, "run_fixtures", _spy_offline)

    fixtures_cli.main(["--only", "T-02a"])

    assert captured == ["Fixtures"]


async def test_fixtures_harness_worked_wraps_work_in_alert_progress(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    seen: list[tuple[int, str, bool]] = []
    book = fixtures_harness.fixture_book()
    chosen = book.fixtures[:2]

    @contextmanager
    def _spy_progress(total: int, title: str, *, enabled: bool = True):
        seen.append((total, title, enabled))
        yield

    async def _noop_work(*_: object, **__: object) -> None:
        pass

    monkeypatch.setattr(build_half, "alert_progress", _spy_progress)
    monkeypatch.setattr(build_half, "work", _noop_work)
    monkeypatch.setattr(fixtures_harness, "score", lambda _folder, _fixtures: [])
    folder = tmp_path / "fixtures-test"
    folder.mkdir()
    settings = build_half.settings_for(folder.name, "http://127.0.0.1:9", [item.alert_id for item in chosen])

    await fixtures_harness._worked(
        chosen,
        settings,
        folder,
        fixtures_harness.NoModel(),
        progress_title="Live Fixtures",
    )

    assert seen == [(2, "Live Fixtures", True)]


# ---------- dev dependency ----------


def test_pyproject_declares_tqdm_in_dev_dependencies() -> None:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert any(dep.startswith("tqdm") for dep in data["dependency-groups"]["dev"])


def test_pyproject_keeps_tqdm_out_of_runtime_dependencies() -> None:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert not any(dep.startswith("tqdm") for dep in data["project"]["dependencies"])
