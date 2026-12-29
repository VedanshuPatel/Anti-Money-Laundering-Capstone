"""The one durable store of a run (docs/contracts.md section 5.3, ADR 0004)."""

from typing import Protocol

from pydantic import JsonValue

from aml_agent.contracts import (
    AlertSummary,
    Attempt,
    Draft,
    Progress,
    RunInfo,
    RunState,
    ScreeningSearch,
    SeenStatus,
    Step,
)


class Journal(Protocol):
    """Resume and "post once" both depend on it. Raises only `RunMismatch` and `JournalCorrupt`."""

    async def open_run(self, run: RunInfo) -> None:
        """Create or reopen the run. Refuse a service URL, dataset or image that differs from the stored one (R-07)."""
        ...

    async def record_seen(self, row: AlertSummary) -> SeenStatus:
        """Record `first_seen` for a new alert. Say whether the row is new, unchanged or changed."""
        ...

    async def seen_alerts(self) -> tuple[str, ...]:
        """Every alert this run has ever seen, in the order first seen. Each needs an entry in `submissions.json`."""
        ...

    async def mark_started(self, alert_id: str) -> None:
        """Record `started`."""
        ...

    async def save_step(self, alert_id: str, step: Step, payload: JsonValue, graph_snapshot: JsonValue) -> None:
        """Save one finished step, its findings and the graph snapshot, in one transaction."""
        ...

    async def load_progress(self, alert_id: str) -> Progress:
        """The last finished step, its saved findings and the latest snapshot, for that alert only."""
        ...

    async def record_screening_attempt(self, alert_id: str, name_key: str, n: int) -> None:
        """Written before the search is sent."""
        ...

    async def screening_attempts(self, alert_id: str, name_key: str) -> int:
        """How many attempts this alert has used for that name."""
        ...

    async def release_screening_attempt(self, alert_id: str, name_key: str, n: int) -> None:
        """Release only the pending reservation the gateway confirmed was never sent (OP-48)."""
        ...

    async def save_screening_result(self, alert_id: str, attempt: Attempt, response: ScreeningSearch | None) -> None:
        """Save the outcome of a reserved attempt and its checked answer together."""
        ...

    async def load_screening_results(
        self, alert_id: str, name_key: str
    ) -> tuple[tuple[Attempt, ...], ScreeningSearch | None]:
        """Return completed attempts in order and the answer, if one was received."""
        ...

    async def mark_post_started(self, alert_id: str, draft: Draft, draft_hash: str) -> None:
        """Written before the review is posted."""
        ...

    async def save_receipt(self, alert_id: str, review_id: str, draft_hash: str) -> None:
        """The receipt of a posted review."""
        ...

    async def mark_receipt_confirmed(self, alert_id: str) -> None:
        """The read-back showed the review pending with our hash."""
        ...

    async def hold_for_operator(self, alert_id: str, why: str) -> None:
        """A draft that may or may not be queued, or an unfinished alert that changed. `why` is a short code."""
        ...

    async def record_exception(self, alert_id: str, kind: str, detail: str) -> None:
        """An operational exception, such as a review date out of range. No case text in `detail`."""
        ...

    async def posted_drafts(self) -> tuple[Draft, ...]:
        """The drafts from which `submissions.json` is rebuilt."""
        ...

    async def unfinished_alerts(self) -> tuple[str, ...]:
        """What a restart resumes."""
        ...

    async def run_state(self) -> RunState:
        """Every alert with its times and draft, and every exception, for the operations page (plan §9.3)."""
        ...
