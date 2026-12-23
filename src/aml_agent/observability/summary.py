"""What one alert's trace adds up to. The signals are built from these, so a finished trace is read only once."""

import datetime as dt
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from aml_agent.contracts import EditionStatus, Step, TraceEntry

STEP_SAVED = "step"
"""The `input_source` of the entry that holds a finished step's findings."""
REVIEWER = "reviewer"
"""The `agent` of the entry that holds one review of a draft."""
WRITER_NOTE = "writer note"
CODE_NOTE = "code-built note"
"""The `input_source` of a review says who wrote the note."""

READS_DISAGREE = "reads_disagree"


@dataclass(frozen=True)
class AgentWork:
    """What one agent did for one alert. `seconds` is the time it had a call open, so parallel calls count once."""

    calls: int
    retries: int
    seconds: float
    cost_usd: Decimal


@dataclass(frozen=True)
class TraceSummary:
    cost_usd: Decimal
    model_calls: int
    unpriced_calls: int
    """Model calls with no known cost: they failed, or their model has no price in the settings."""
    answered_calls: int
    fallback_calls: int
    replayed_calls: int
    code_built: bool | None
    """Whether code wrote the note that passed the review. None until one has."""
    rejections: Mapping[str, int]
    """How many drafts each check of the reviewer refused."""
    problems: tuple[str, ...]
    """Checks that could not be made, and `reads_disagree` when a second read differs."""
    policy_warnings: tuple[str, ...]
    agents: Mapping[str, AgentWork]


def summarize(trace: Iterable[TraceEntry]) -> TraceSummary:
    entries = tuple(trace)
    models = [entry for entry in entries if entry.prompt_id is not None]
    reviews = [entry for entry in entries if entry.agent == REVIEWER]
    passed = [entry for entry in reviews if _field(entry.output, "passed") is True]
    steps = {entry.step: entry.output for entry in entries if entry.input_source == STEP_SAVED}
    rejections = Counter(
        check for entry in reviews for check in {str(item["check"]) for item in _rows(entry.output, "failures")}
    )
    return TraceSummary(
        cost_usd=_cost(models),
        model_calls=len(models),
        unpriced_calls=sum(entry.cost_usd is None for entry in models),
        answered_calls=sum(entry.fallback is not None for entry in models),
        fallback_calls=sum(entry.fallback is True for entry in models),
        replayed_calls=sum(entry.replayed is True for entry in models),
        code_built=passed[-1].input_source == CODE_NOTE if passed else None,
        rejections=rejections,
        problems=tuple(dict.fromkeys(_problems(steps))),
        policy_warnings=tuple(_policy_warnings(steps)),
        agents=_agents(entry for entry in entries if entry.input_source != STEP_SAVED and entry.agent != REVIEWER),
    )


def _cost(entries: Iterable[TraceEntry]) -> Decimal:
    return sum((entry.cost_usd for entry in entries if entry.cost_usd is not None), Decimal(0))


# ---------- saved findings ----------
# A step's output is JSON. One that has another shape is passed over, because a figure must never stop a run.
def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else None


def _rows(value: Any, name: str) -> list[dict[str, Any]]:
    rows = _field(value, name)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _problems(steps: Mapping[str, Any]) -> Iterator[str]:
    yield from (str(flag.get("code")) for flag in _rows(steps.get(Step.DECISION), "failed_checks"))
    if any(read.get("agrees") is False for read in _rows(steps.get(Step.SECOND_READS), "reads")):
        yield READS_DISAGREE


def _policy_warnings(steps: Mapping[str, Any]) -> Iterator[str]:
    for edition in _rows(_field(steps.get(Step.EDITIONS), "result"), "editions"):
        if edition.get("status") != EditionStatus.KNOWN:
            yield f"{edition.get('policy_id')} {edition.get('status')}"


# ---------- agents ----------
def _agents(calls: Iterable[TraceEntry]) -> dict[str, AgentWork]:
    by_agent: dict[str, list[TraceEntry]] = {}
    for call in calls:
        by_agent.setdefault(call.agent, []).append(call)
    return {
        agent: AgentWork(
            calls=len(entries),
            retries=sum(entry.retries for entry in entries),
            seconds=_time_open(entries),
            cost_usd=_cost(entries),
        )
        for agent, entries in by_agent.items()
    }


def _time_open(entries: Iterable[TraceEntry]) -> float:
    """The seconds in which at least one of the calls was open."""
    total, until = dt.timedelta(0), dt.datetime.min.replace(tzinfo=dt.UTC)
    for entry in sorted(entries, key=lambda entry: entry.started_at):
        end = entry.started_at + dt.timedelta(milliseconds=entry.duration_ms)
        total += max(dt.timedelta(0), end - max(entry.started_at, until))
        until = max(until, end)
    return total.total_seconds()
