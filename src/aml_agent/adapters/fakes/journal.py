"""A journal held in memory. It keeps what the sqlite journal keeps, and nothing outlives the object."""

import datetime as dt
import json

from pydantic import JsonValue

from aml_agent.adapters.fakes.clock import FakeClock
from aml_agent.contracts import (
    AlertState,
    AlertSummary,
    Attempt,
    Draft,
    JournalCorrupt,
    Progress,
    RecordedException,
    RunInfo,
    RunMismatch,
    RunState,
    ScreeningSearch,
    SeenStatus,
    Step,
)
from aml_agent.ports import Clock


def _copy(value: JsonValue) -> JsonValue:
    """A copy the caller can't change, as a value written to disk and read back would be."""
    copied: JsonValue = json.loads(json.dumps(value))
    return copied


class MemoryJournal:
    """Also exposes `exceptions` and `held`, so a test can see what was recorded for the operator."""

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock or FakeClock()
        self._times: dict[tuple[str, str], dt.datetime] = {}
        self._run: RunInfo | None = None
        self._seen: dict[str, AlertSummary] = {}
        self._findings: dict[str, dict[Step, JsonValue]] = {}
        self._graphs: dict[str, JsonValue] = {}
        self._attempts: dict[tuple[str, str], int] = {}
        self._results: dict[tuple[str, str], tuple[tuple[Attempt, ...], ScreeningSearch | None]] = {}
        self._posts: dict[str, tuple[Draft, str]] = {}
        self._receipts: dict[str, tuple[str, str]] = {}
        self._confirmed: set[str] = set()
        self.held: dict[str, str] = {}
        self.exceptions: list[tuple[str, str, str]] = []
        self._exception_times: list[dt.datetime] = []

    def _mark(self, alert_id: str, mark: str) -> None:
        """Keep the time of the first mark."""
        self._times.setdefault((alert_id, mark), self._clock.now())

    async def open_run(self, run: RunInfo) -> None:
        if self._run is None:
            self._run = run
            return
        for field in ("service_url", "dataset"):
            if getattr(run, field) != getattr(self._run, field):
                raise RunMismatch(f"run {self._run.run_name} belongs to another {field}")
        if None not in (run.image_digest, self._run.image_digest) and run.image_digest != self._run.image_digest:
            raise RunMismatch(f"run {self._run.run_name} was started by another image")

    async def record_seen(self, row: AlertSummary) -> SeenStatus:
        first = self._seen.get(row.alert_id)
        if first is None:
            self._seen[row.alert_id] = row
            self._mark(row.alert_id, "first_seen")
            return SeenStatus.NEW
        return SeenStatus.UNCHANGED if first == row else SeenStatus.CHANGED

    async def seen_alerts(self) -> tuple[str, ...]:
        return tuple(self._seen)

    async def mark_started(self, alert_id: str) -> None:
        self._mark(alert_id, "started")

    async def save_step(self, alert_id: str, step: Step, payload: JsonValue, graph_snapshot: JsonValue) -> None:
        self._findings.setdefault(alert_id, {})[step] = _copy(payload)
        self._mark(alert_id, step)
        self._graphs[alert_id] = _copy(graph_snapshot)

    async def load_progress(self, alert_id: str) -> Progress:
        findings = self._findings.get(alert_id, {})
        return Progress(
            last_step=next(reversed(findings), None),
            findings={step: _copy(payload) for step, payload in findings.items()},
            graph_snapshot=_copy(self._graphs.get(alert_id)),
        )

    async def record_screening_attempt(self, alert_id: str, name_key: str, n: int) -> None:
        key = (alert_id, name_key)
        self._attempts[key] = max(self._attempts.get(key, 0), n)

    async def screening_attempts(self, alert_id: str, name_key: str) -> int:
        return self._attempts.get((alert_id, name_key), 0)

    async def release_screening_attempt(self, alert_id: str, name_key: str, n: int) -> None:
        key = (alert_id, name_key)
        completed, _ = self._results.get(key, ((), None))
        if n < 1 or self._attempts.get(key) != n or (completed and completed[-1].n >= n):
            raise JournalCorrupt("Only the pending screening attempt can be released")
        self._attempts[key] = n - 1

    async def save_screening_result(self, alert_id: str, attempt: Attempt, response: ScreeningSearch | None) -> None:
        key = (alert_id, attempt.name_key)
        previous, answer = self._results.get(key, ((), None))
        if self._attempts.get(key) != attempt.n or answer or (previous and previous[-1].n >= attempt.n):
            raise JournalCorrupt("A screening result must complete the current reservation once")
        self._results[key] = ((*previous, attempt), response)

    async def load_screening_results(
        self, alert_id: str, name_key: str
    ) -> tuple[tuple[Attempt, ...], ScreeningSearch | None]:
        return self._results.get((alert_id, name_key), ((), None))

    async def mark_post_started(self, alert_id: str, draft: Draft, draft_hash: str) -> None:
        self._posts[alert_id] = (draft, draft_hash)
        self._mark(alert_id, "post_started")

    async def save_receipt(self, alert_id: str, review_id: str, draft_hash: str) -> None:
        self._receipts[alert_id] = (review_id, draft_hash)

    async def mark_receipt_confirmed(self, alert_id: str) -> None:
        self._confirmed.add(alert_id)
        self._mark(alert_id, "receipt_confirmed")

    async def hold_for_operator(self, alert_id: str, why: str) -> None:
        self.held[alert_id] = why
        self._mark(alert_id, "held")

    async def record_exception(self, alert_id: str, kind: str, detail: str) -> None:
        self.exceptions.append((alert_id, kind, detail))
        self._exception_times.append(self._clock.now())

    async def posted_drafts(self) -> tuple[Draft, ...]:
        return tuple(draft for draft, _ in self._posts.values())

    async def unfinished_alerts(self) -> tuple[str, ...]:
        stopped = {alert_id for alert_id, kind, _ in self.exceptions if kind == "review_date_out_of_range"}
        return tuple(
            alert_id
            for alert_id in self._seen
            if alert_id not in self._confirmed and alert_id not in self.held and alert_id not in stopped
        )

    async def run_state(self) -> RunState:
        return RunState(
            alerts=tuple(self._state(alert_id) for alert_id in self._seen),
            exceptions=tuple(
                RecordedException(alert_id=alert_id, kind=kind, detail=detail, at=at)
                for (alert_id, kind, detail), at in zip(self.exceptions, self._exception_times, strict=True)
            ),
        )

    def _state(self, alert_id: str) -> AlertState:
        last_step = next(reversed(self._findings.get(alert_id, {})), None)
        draft, _ = self._posts.get(alert_id, (None, ""))
        return AlertState(
            alert_id=alert_id,
            first_seen=self._times[alert_id, "first_seen"],
            started=self._times.get((alert_id, "started")),
            last_step=last_step,
            last_step_at=None if last_step is None else self._times[alert_id, last_step],
            post_started=self._times.get((alert_id, "post_started")),
            receipt_confirmed=self._times.get((alert_id, "receipt_confirmed")),
            held_at=self._times.get((alert_id, "held")),
            held_why=self.held.get(alert_id),
            draft=draft,
        )
