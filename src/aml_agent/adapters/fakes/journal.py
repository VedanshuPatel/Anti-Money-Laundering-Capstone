"""A journal held in memory. It keeps what the sqlite journal keeps, and nothing outlives the object."""

import json

from pydantic import JsonValue

from aml_agent.contracts import (
    AlertSummary,
    Attempt,
    Draft,
    JournalCorrupt,
    Progress,
    RunInfo,
    RunMismatch,
    ScreeningSearch,
    SeenStatus,
    Step,
)


def _copy(value: JsonValue) -> JsonValue:
    """A copy the caller can't change, as a value written to disk and read back would be."""
    copied: JsonValue = json.loads(json.dumps(value))
    return copied


class MemoryJournal:
    """Also exposes `exceptions` and `held`, so a test can see what was recorded for the operator."""

    def __init__(self) -> None:
        self._run: RunInfo | None = None
        self._seen: dict[str, AlertSummary] = {}
        self._started: set[str] = set()
        self._findings: dict[str, dict[Step, JsonValue]] = {}
        self._graphs: dict[str, JsonValue] = {}
        self._attempts: dict[tuple[str, str], int] = {}
        self._results: dict[tuple[str, str], tuple[tuple[Attempt, ...], ScreeningSearch | None]] = {}
        self._posts: dict[str, tuple[Draft, str]] = {}
        self._receipts: dict[str, tuple[str, str]] = {}
        self._confirmed: set[str] = set()
        self.held: dict[str, str] = {}
        self.exceptions: list[tuple[str, str, str]] = []

    async def open_run(self, run: RunInfo) -> None:
        if self._run is None:
            self._run = run
            return
        for field in ("service_url", "dataset"):
            if getattr(run, field) != getattr(self._run, field):
                raise RunMismatch(f"run {self._run.run_name} belongs to another {field}")

    async def record_seen(self, row: AlertSummary) -> SeenStatus:
        first = self._seen.get(row.alert_id)
        if first is None:
            self._seen[row.alert_id] = row
            return SeenStatus.NEW
        return SeenStatus.UNCHANGED if first == row else SeenStatus.CHANGED

    async def seen_alerts(self) -> tuple[str, ...]:
        return tuple(self._seen)

    async def mark_started(self, alert_id: str) -> None:
        self._started.add(alert_id)

    async def save_step(self, alert_id: str, step: Step, payload: JsonValue, graph_snapshot: JsonValue) -> None:
        self._findings.setdefault(alert_id, {})[step] = _copy(payload)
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

    async def save_receipt(self, alert_id: str, review_id: str, draft_hash: str) -> None:
        self._receipts[alert_id] = (review_id, draft_hash)

    async def mark_receipt_confirmed(self, alert_id: str) -> None:
        self._confirmed.add(alert_id)

    async def hold_for_operator(self, alert_id: str, why: str) -> None:
        self.held[alert_id] = why

    async def record_exception(self, alert_id: str, kind: str, detail: str) -> None:
        self.exceptions.append((alert_id, kind, detail))

    async def posted_drafts(self) -> tuple[Draft, ...]:
        return tuple(draft for draft, _ in self._posts.values())

    async def unfinished_alerts(self) -> tuple[str, ...]:
        return tuple(
            alert_id for alert_id in self._seen if alert_id not in self._confirmed and alert_id not in self.held
        )
