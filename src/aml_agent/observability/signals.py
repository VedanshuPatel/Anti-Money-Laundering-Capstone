"""The signals of plan §9.3, worked out from the journal's times and the summary of each trace.

The figures are about finished alerts: those whose receipt is confirmed. A stopped alert is left out of them, because it
would distort them, and has a row for the operator instead (OP-38). "The last 20" are the last 20 to finish.
"""

import datetime as dt
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from statistics import median
from typing import Protocol

from aml_agent.contracts import AlertState, ReasonCode, RunState, ScreeningResult
from aml_agent.observability.summary import TraceSummary

RECENT = 20
FEWEST_TO_FLAG = 3
"""A reason needs this many of the last alerts before its rate is flagged, so one alert is never a jump [Assumed]."""

RUNBOOKS = {
    1: "A breaker is open",
    2: "Completion time is high",
    3: "A draft has no confirmed receipt",
    4: "An alert has waited too long",
    5: "Screening is unavailable too often",
    6: "Too many alerts escalate on a failed check or a disagreement",
    7: "The escalation rate for a reason code has jumped",
    8: "Cost per alert is high",
    9: "Too many code-built notes",
    10: "An operational exception",
    11: "Policy text differs from the reviewed text",
    12: "An alert changed after it was handled",
}
"""The headings of docs/runbooks.md. A test keeps the two the same."""

_ROW_CHANGED = "queue_row_changed"
_ALERT_CHANGED = "alert_changed"
_GOES_ON = frozenset({_ROW_CHANGED})
"""An exception that does not stop its alert."""


class Breaker(Protocol):
    """What the page shows for one breaker (docs/reliability-slo.md section 4)."""

    @property
    def name(self) -> str: ...
    @property
    def state(self) -> str: ...
    @property
    def opened_at(self) -> dt.datetime | None: ...
    @property
    def times_opened(self) -> int: ...
    @property
    def seconds_open(self) -> float: ...


@dataclass(frozen=True)
class Signal:
    key: str
    label: str
    value: float | Decimal | None
    """None when there is nothing to measure yet."""
    shown: str
    watch: str = ""
    """The watch level in words. Empty for a figure that has none."""
    past: bool = False
    runbook: int | None = None
    about: str = ""


@dataclass(frozen=True)
class OperatorRow:
    """One alert that a person must look at (OP-38)."""

    alert_id: str
    reason: str
    detail: str
    at: dt.datetime
    last_step: str | None
    has_entry: bool
    """Whether it has an entry in `submissions.json`."""
    runbooks: tuple[int, ...]


@dataclass(frozen=True)
class ReasonRate:
    code: str
    overall: float
    recent: float
    earlier: float | None
    doubled: bool


@dataclass(frozen=True)
class AgentFigures:
    name: str
    alerts: int
    calls: int
    retries: int
    median_seconds: float
    p95_seconds: float
    mean_cost_usd: Decimal
    highest_cost_usd: Decimal


@dataclass(frozen=True)
class Report:
    at: dt.datetime
    seen: int
    finished: int
    stopped: int
    cost_usd: Decimal
    """Every priced model call of the run, also of alerts that never finished."""
    replayed_calls: int
    needs_operator: tuple[OperatorRow, ...]
    signals: tuple[Signal, ...]
    breakers: tuple[Breaker, ...]
    in_progress: tuple[AlertState, ...]
    reasons: tuple[ReasonRate, ...]
    rejections: Mapping[str, int]
    agents: tuple[AgentFigures, ...]

    def signal(self, key: str) -> Signal:
        return next(signal for signal in self.signals if signal.key == key)


def measure(
    state: RunState, traces: Mapping[str, TraceSummary], *, breakers: Sequence[Breaker], now: dt.datetime
) -> Report:
    done = sorted(
        (alert for alert in state.alerts if alert.receipt_confirmed is not None),
        key=lambda a: a.receipt_confirmed or now,
    )
    rows = _operator_rows(state)
    stopped = _stopped_ids(state)
    open_alerts = [a for a in state.alerts if a.receipt_confirmed is None and a.alert_id not in stopped]
    summaries = [traces[alert.alert_id] for alert in done if alert.alert_id in traces]
    recent = [traces[alert.alert_id] for alert in done[-RECENT:] if alert.alert_id in traces]
    reasons = tuple(_reason_rates(done))
    return Report(
        at=now,
        seen=len(state.alerts),
        finished=len(done),
        stopped=len(stopped),
        cost_usd=sum((trace.cost_usd for trace in traces.values()), Decimal(0)),
        replayed_calls=sum(trace.replayed_calls for trace in traces.values()),
        needs_operator=rows,
        signals=(
            _breaker_open(breakers, now),
            *_times(state.alerts, done),
            _oldest_waiting(open_alerts, now),
            _no_receipt(state.alerts),
            _screening_unavailable(done[-RECENT:]),
            _failed_checks(recent),
            _reason_rate(reasons),
            _cost_per_alert(recent),
            _code_built_notes(summaries),
            _fallback_share(traces.values()),
            _exceptions(rows),
            _row_changed(rows),
            _policy_text(traces.values()),
        ),
        breakers=tuple(breakers),
        in_progress=tuple(alert for alert in open_alerts if alert.started is not None),
        reasons=reasons,
        rejections=sum((Counter(trace.rejections) for trace in traces.values()), Counter()),
        agents=tuple(_agent_figures(summaries)),
    )


# ---------- arithmetic ----------
def _p95(values: Iterable[float]) -> float | None:
    """The nearest-rank percentile: the smallest value that at least 95% of the values do not exceed."""
    ranked = sorted(values)
    return ranked[-(-95 * len(ranked) // 100) - 1] if ranked else None


def _minutes(start: dt.datetime, end: dt.datetime) -> float:
    return (end - start).total_seconds() / 60


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


# ---------- alerts for the operator (OP-38) ----------
def _operator_rows(state: RunState) -> tuple[OperatorRow, ...]:
    """One row per alert, the longest waiting first. An alert that failed and then finished needs nobody."""
    alerts = {alert.alert_id: alert for alert in state.alerts}
    found: dict[str, list[tuple[dt.datetime, str, str]]] = {}
    for alert in state.alerts:
        if alert.held_at is not None and alert.receipt_confirmed is None:
            found.setdefault(alert.alert_id, []).append((alert.held_at, alert.held_why or "held", ""))
    for item in state.exceptions:
        known = alerts.get(item.alert_id)
        finished = known is not None and known.receipt_confirmed is not None
        if not finished or item.kind in _GOES_ON:
            found.setdefault(item.alert_id, []).append((item.at, item.kind, item.detail))
    rows = [_operator_row(alert_id, alerts.get(alert_id), events) for alert_id, events in found.items()]
    return tuple(sorted(rows, key=lambda row: row.at))


def _operator_row(alert_id: str, alert: AlertState | None, events: list[tuple[dt.datetime, str, str]]) -> OperatorRow:
    events = sorted(events)
    reasons = tuple(dict.fromkeys(reason for _, reason, _ in events))
    return OperatorRow(
        alert_id=alert_id,
        reason=", ".join(reasons),
        detail=", ".join(dict.fromkeys(detail for _, _, detail in events if detail)),
        at=events[-1][0],
        last_step=alert.last_step if alert else None,
        has_entry=alert is not None and alert.draft is not None,
        runbooks=tuple(dict.fromkeys(_runbook_for(reason, alert) for reason in reasons)),
    )


def _runbook_for(reason: str, alert: AlertState | None) -> int:
    if reason in (_ROW_CHANGED, _ALERT_CHANGED):
        return 12
    return 3 if alert is not None and reason == alert.held_why else 10


def _stopped_ids(state: RunState) -> frozenset[str]:
    """The alerts that ended with no confirmed receipt."""
    ended = {alert.alert_id for alert in state.alerts if alert.held_at is not None}
    ended |= {item.alert_id for item in state.exceptions if item.kind not in _GOES_ON}
    return frozenset(ended - {alert.alert_id for alert in state.alerts if alert.receipt_confirmed is not None})


def _exceptions(rows: Iterable[OperatorRow]) -> Signal:
    ids = [row.alert_id for row in rows if 10 in row.runbooks]
    return _listed("exceptions", "Operational exceptions", ids, runbook=10)


def _row_changed(rows: Iterable[OperatorRow]) -> Signal:
    ids = [row.alert_id for row in rows if 12 in row.runbooks]
    return _listed("row_changed", "Alerts whose record changed", ids, runbook=12)


def _listed(key: str, label: str, items: Sequence[str], *, runbook: int, past: bool | None = None) -> Signal:
    return Signal(
        key,
        label,
        len(items),
        str(len(items)),
        "Any",
        past=bool(items) if past is None else past,
        runbook=runbook,
        about=", ".join(items),
    )


# ---------- times ----------
def _times(alerts: Iterable[AlertState], done: Sequence[AlertState]) -> tuple[Signal, ...]:
    """The 10-minute target is judged from `started`. Waiting has the queue target instead (OP-40)."""
    worked = _p95(_minutes(a.started, a.receipt_confirmed) for a in done if a.started and a.receipt_confirmed)
    complete = _p95(_minutes(a.first_seen, a.receipt_confirmed) for a in done if a.receipt_confirmed)
    pickup = _p95(_minutes(a.first_seen, a.started) for a in alerts if a.started)
    queue = None
    if done and done[-1].receipt_confirmed:
        queue = _minutes(min(a.first_seen for a in done), done[-1].receipt_confirmed)
    return (
        _time("working_time", "Working time, 95th percentile", worked, "started to receipt confirmed", limit=10),
        _time("completion_time", "Completion time, 95th percentile", complete, "first seen to receipt confirmed"),
        _time("pickup_time", "Pickup time, 95th percentile", pickup, "first seen to started"),
        _time("queue_time", "Queue time", queue, "first alert seen to the last receipt", limit=45),
    )


def _time(key: str, label: str, minutes: float | None, about: str, *, limit: int | None = None) -> Signal:
    return Signal(
        key,
        label,
        minutes,
        "None yet" if minutes is None else f"{minutes:.1f} min",
        f"Over {limit} min" if limit else "",
        past=limit is not None and minutes is not None and minutes > limit,
        runbook=2 if limit else None,
        about=about,
    )


def _oldest_waiting(open_alerts: Sequence[AlertState], now: dt.datetime) -> Signal:
    oldest = min(open_alerts, key=lambda alert: alert.first_seen, default=None)
    age = None if oldest is None else _minutes(oldest.first_seen, now)
    return Signal(
        "oldest_waiting",
        "Oldest unfinished alert",
        age,
        "None" if age is None else f"{age:.1f} min",
        "Over 30 min",
        past=age is not None and age > 30,
        runbook=4,
        about="" if oldest is None else oldest.alert_id,
    )


def _breaker_open(breakers: Iterable[Breaker], now: dt.datetime) -> Signal:
    ages = {b.name: _minutes(b.opened_at, now) for b in breakers if b.state != "closed" and b.opened_at is not None}
    longest = max(ages.values(), default=None)
    return Signal(
        "breaker_open",
        "Breaker open",
        longest,
        "None" if longest is None else f"{longest:.1f} min",
        "Over 2 min",
        past=longest is not None and longest > 2,
        runbook=1,
        about=", ".join(ages),
    )


def _no_receipt(alerts: Iterable[AlertState]) -> Signal:
    """An alert that is being posted right now is listed. It needs someone only once it is held."""
    drafts = [alert for alert in alerts if alert.draft is not None and alert.receipt_confirmed is None]
    return _listed(
        "no_receipt",
        "Drafts with no confirmed receipt",
        [alert.alert_id for alert in drafts],
        runbook=3,
        past=any(alert.held_at is not None for alert in drafts),
    )


# ---------- shares ----------
def _part(
    key: str, label: str, part: int, whole: int, *, limit: float | None = None, runbook: int | None = None
) -> Signal:
    share = _share(part, whole)
    return Signal(
        key,
        label,
        share,
        "None yet" if share is None else f"{share:.0%}",
        f"Over {limit:.0%}" if limit else "",
        past=share is not None and limit is not None and share > limit,
        runbook=runbook,
        about="" if share is None else f"{part} of {whole}",
    )


def _screening_unavailable(recent: Sequence[AlertState]) -> Signal:
    bad = sum(a.draft is not None and a.draft.screening_result is ScreeningResult.UNAVAILABLE for a in recent)
    label = f"Screening unavailable, last {RECENT} alerts"
    return _part("screening_unavailable", label, bad, len(recent), limit=0.10, runbook=5)


def _failed_checks(recent: Sequence[TraceSummary]) -> Signal:
    bad = sum(bool(trace.problems) for trace in recent)
    label = f"Failed check or disagreement, last {RECENT} alerts"
    return _part("failed_checks", label, bad, len(recent), limit=0.15, runbook=6)


def _code_built_notes(summaries: Sequence[TraceSummary]) -> Signal:
    known = [trace.code_built for trace in summaries if trace.code_built is not None]
    return _part("code_built_notes", "Code-built notes", sum(known), len(known), limit=0.05, runbook=9)


def _fallback_share(traces: Iterable[TraceSummary]) -> Signal:
    pairs = [(trace.fallback_calls, trace.answered_calls) for trace in traces]
    label = "Model calls answered by the fallback"
    return _part("fallback_share", label, sum(part for part, _ in pairs), sum(whole for _, whole in pairs))


def _policy_text(traces: Iterable[TraceSummary]) -> Signal:
    warnings = sorted({warning for trace in traces for warning in trace.policy_warnings})
    return _listed("policy_text", "Policy text that differs", warnings, runbook=11)


# ---------- escalation by reason ----------
def _reason_rates(done: Sequence[AlertState]) -> Iterable[ReasonRate]:
    """The last 20 alerts against all those before them. With fewer than 20 before, a rate is not judged [Assumed]."""

    def carrying(code: ReasonCode, alerts: Sequence[AlertState]) -> int:
        return sum(alert.draft is not None and code in alert.draft.reasons for alert in alerts)

    earlier, recent = done[:-RECENT], done[-RECENT:]
    for code in ReasonCode:
        before, now = carrying(code, earlier), carrying(code, recent)
        yield ReasonRate(
            code=code.value,
            overall=_share(before + now, len(done)) or 0,
            recent=_share(now, len(recent)) or 0,
            earlier=_share(before, len(earlier)),
            doubled=len(earlier) >= RECENT and now >= FEWEST_TO_FLAG and now * len(earlier) >= 2 * before * len(recent),
        )


def _reason_rate(reasons: Iterable[ReasonRate]) -> Signal:
    doubled = [rate.code for rate in reasons if rate.doubled]
    return Signal(
        "reason_rate",
        "Reasons whose escalation rate doubled",
        len(doubled),
        str(len(doubled)),
        "Doubles against the run so far",
        past=bool(doubled),
        runbook=7,
        about=", ".join(doubled),
    )


# ---------- cost ----------
def _cost_per_alert(recent: Sequence[TraceSummary]) -> Signal:
    calls, unpriced = sum(trace.model_calls for trace in recent), sum(trace.unpriced_calls for trace in recent)
    known = calls > unpriced
    average = sum((trace.cost_usd for trace in recent), Decimal(0)) / len(recent) if known else None
    return Signal(
        "cost_per_alert",
        f"Cost per alert, average of the last {RECENT}",
        average,
        "Not known" if average is None else f"USD {average:.3f}",
        "Over USD 0.40",
        past=average is not None and average > Decimal("0.40"),
        runbook=8,
        about=f"{unpriced} of {_plural(calls, 'model call')} have no known cost" if unpriced else "",
    )


# ---------- agents ----------
def _agent_figures(summaries: Sequence[TraceSummary]) -> Iterable[AgentFigures]:
    for name in dict.fromkeys(name for trace in summaries for name in trace.agents):
        work = [trace.agents[name] for trace in summaries if name in trace.agents]
        seconds, costs = [item.seconds for item in work], [item.cost_usd for item in work]
        yield AgentFigures(
            name=name,
            alerts=len(work),
            calls=sum(item.calls for item in work),
            retries=sum(item.retries for item in work),
            median_seconds=median(seconds),
            p95_seconds=_p95(seconds) or 0,
            mean_cost_usd=sum(costs, Decimal(0)) / len(work),
            highest_cost_usd=max(costs),
        )
