"""The journal on disk: one SQLite file per run, with one writer (docs/contracts.md section 5.3, ADR 0004).

Every call is a job on one queue. One task takes the jobs in order and runs each in its own transaction, so a job is
saved whole or not at all, and the call returns only when it is on disk. A job whose caller was cancelled still runs.
"""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from pydantic import JsonValue, ValidationError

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

LAYOUT = 1
"""Raised when a table changes. A file with another layout is refused, never converted."""

_TABLES = """
CREATE TABLE run (id INTEGER PRIMARY KEY CHECK (id = 1), info TEXT NOT NULL);
CREATE TABLE seen (
    position INTEGER PRIMARY KEY, alert_id TEXT NOT NULL UNIQUE, summary TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE marks (
    alert_id TEXT NOT NULL, mark TEXT NOT NULL, detail TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (alert_id, mark));
CREATE TABLE steps (
    position INTEGER PRIMARY KEY, alert_id TEXT NOT NULL, step TEXT NOT NULL, findings TEXT NOT NULL,
    graph TEXT NOT NULL, at TEXT NOT NULL, UNIQUE (alert_id, step));
CREATE TABLE screening_attempts (
    alert_id TEXT NOT NULL, name_key TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (alert_id, name_key));
CREATE TABLE screening_results (
    alert_id TEXT NOT NULL, name_key TEXT NOT NULL, n INTEGER NOT NULL, attempt TEXT NOT NULL, response TEXT,
    PRIMARY KEY (alert_id, name_key, n));
CREATE TABLE posts (
    position INTEGER PRIMARY KEY, alert_id TEXT NOT NULL UNIQUE, draft TEXT NOT NULL, draft_hash TEXT NOT NULL,
    at TEXT NOT NULL);
CREATE TABLE receipts (
    alert_id TEXT PRIMARY KEY, review_id TEXT NOT NULL, draft_hash TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE exceptions (
    position INTEGER PRIMARY KEY, alert_id TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL, at TEXT NOT NULL);
"""

_STARTED = "started"
_CONFIRMED = "receipt_confirmed"
_HELD = "held"

type _Job[T] = Callable[[sqlite3.Connection], T]


@asynccontextmanager
async def open_journal(path: Path, *, clock: Clock) -> AsyncIterator["SqliteJournal"]:
    """Open or create the journal, and close it once every write already asked for is saved.

    Raises `JournalCorrupt` for a file that can't be read, or one that another run has open.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    journal = SqliteJournal(_connect(path), clock=clock)
    try:
        yield journal
    finally:
        await journal.aclose()


def _connect(path: Path) -> sqlite3.Connection:
    # Jobs run in worker threads, but the writer task runs one at a time.
    database = sqlite3.connect(path, timeout=0, isolation_level=None, check_same_thread=False)
    try:
        # The lock is held until the file is closed. Two runs on one folder could each post the same review.
        database.execute("PRAGMA locking_mode = EXCLUSIVE")
        database.execute("PRAGMA synchronous = FULL")
        database.execute("BEGIN EXCLUSIVE")
        _check_layout(database)
        database.execute("COMMIT")
    except sqlite3.Error as error:
        database.close()
        if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
            raise JournalCorrupt(f"{path} is in use by another run") from error
        raise JournalCorrupt(f"{path} can't be read: {error}") from error
    except JournalCorrupt:
        database.close()
        raise
    return database


def _check_layout(database: sqlite3.Connection) -> None:
    [(layout,)] = database.execute("PRAGMA user_version")
    [(tables,)] = database.execute("SELECT count(*) FROM sqlite_master")
    if layout == 0 and tables == 0:
        for statement in _TABLES.split(";"):
            database.execute(statement)
        database.execute(f"PRAGMA user_version = {LAYOUT}")
    elif layout != LAYOUT:
        raise JournalCorrupt(f"The journal has layout {layout}, and this version reads layout {LAYOUT}")
    [(health,)] = database.execute("PRAGMA quick_check(1)")
    if health != "ok":
        raise JournalCorrupt(f"The journal is damaged: {health}")


class SqliteJournal:
    """Use `open_journal`. This class owns the connection it is given."""

    def __init__(self, database: sqlite3.Connection, *, clock: Clock) -> None:
        self._database = database
        self._clock = clock
        self._jobs: asyncio.Queue[tuple[_Job[Any], asyncio.Future[Any]] | None] = asyncio.Queue()
        self._closed = False
        self._writer = asyncio.create_task(self._write())

    async def aclose(self) -> None:
        """Finish the jobs already asked for, then release the file."""
        if self._closed:
            return
        self._closed = True
        self._jobs.put_nowait(None)
        try:
            await self._writer
        finally:
            self._database.close()

    # ---------- the one writer ----------
    async def _write(self) -> None:
        while (item := await self._jobs.get()) is not None:
            job, done = item
            try:
                result = await asyncio.to_thread(self._transact, job)
            except Exception as error:
                if not done.done():
                    done.set_exception(error)
            else:
                if not done.done():
                    done.set_result(result)

    def _transact[T](self, job: _Job[T]) -> T:
        try:
            self._database.execute("BEGIN")
            try:
                result = job(self._database)
                self._database.execute("COMMIT")
            except BaseException:
                if self._database.in_transaction:
                    self._database.execute("ROLLBACK")
                raise
        except (sqlite3.Error, ValidationError, json.JSONDecodeError) as error:
            raise JournalCorrupt(f"The journal can't be used: {type(error).__name__}") from error
        return result

    async def _run[T](self, job: _Job[T]) -> T:
        if self._closed:
            raise JournalCorrupt("The journal is closed")
        done: asyncio.Future[T] = asyncio.get_running_loop().create_future()
        self._jobs.put_nowait((job, done))
        return await done

    async def _execute(self, statement: str, *values: str | int) -> None:
        def job(database: sqlite3.Connection) -> None:
            database.execute(statement, values)

        await self._run(job)

    async def _mark(self, alert_id: str, mark: str, detail: str = "") -> None:
        """Keep the time of the first mark: `started` and `receipt_confirmed` are measured from it (plan §9.3)."""
        await self._execute(
            "INSERT INTO marks VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET detail = excluded.detail",
            alert_id,
            mark,
            detail,
            self._now(),
        )

    def _now(self) -> str:
        return self._clock.now().isoformat()

    # ---------- the run ----------
    async def open_run(self, run: RunInfo) -> None:
        def job(database: sqlite3.Connection) -> None:
            stored = database.execute("SELECT info FROM run").fetchone()
            if stored is None:
                database.execute("INSERT INTO run VALUES (1, ?)", (run.model_dump_json(),))
                return
            first = RunInfo.model_validate_json(stored[0])
            for field in ("service_url", "dataset"):
                if getattr(run, field) != getattr(first, field):
                    raise RunMismatch(f"run {first.run_name} belongs to another {field}")
            if None not in (run.image_digest, first.image_digest) and run.image_digest != first.image_digest:
                raise RunMismatch(f"run {first.run_name} was started by another image")

        await self._run(job)

    async def record_seen(self, row: AlertSummary) -> SeenStatus:
        at = self._now()

        def job(database: sqlite3.Connection) -> SeenStatus:
            stored = database.execute("SELECT summary FROM seen WHERE alert_id = ?", (row.alert_id,)).fetchone()
            if stored is None:
                database.execute(
                    "INSERT INTO seen (alert_id, summary, at) VALUES (?, ?, ?)",
                    (row.alert_id, row.model_dump_json(), at),
                )
                return SeenStatus.NEW
            return SeenStatus.UNCHANGED if AlertSummary.model_validate_json(stored[0]) == row else SeenStatus.CHANGED

        return await self._run(job)

    async def seen_alerts(self) -> tuple[str, ...]:
        def job(database: sqlite3.Connection) -> tuple[str, ...]:
            return tuple(alert_id for (alert_id,) in database.execute("SELECT alert_id FROM seen ORDER BY position"))

        return await self._run(job)

    async def mark_started(self, alert_id: str) -> None:
        await self._mark(alert_id, _STARTED)

    # ---------- steps ----------
    async def save_step(self, alert_id: str, step: Step, payload: JsonValue, graph_snapshot: JsonValue) -> None:
        await self._execute(
            "INSERT INTO steps (alert_id, step, findings, graph, at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT DO UPDATE SET findings = excluded.findings, graph = excluded.graph",
            alert_id,
            step.value,
            json.dumps(payload),
            json.dumps(graph_snapshot),
            self._now(),
        )

    async def load_progress(self, alert_id: str) -> Progress:
        def job(database: sqlite3.Connection) -> Progress:
            rows = database.execute(
                "SELECT step, findings, graph FROM steps WHERE alert_id = ? ORDER BY position", (alert_id,)
            ).fetchall()
            findings = {step: json.loads(saved) for step, saved, _ in rows}
            return Progress.model_validate(
                {
                    "last_step": rows[-1][0] if rows else None,
                    "findings": findings,
                    "graph_snapshot": json.loads(rows[-1][2]) if rows else None,
                }
            )

        return await self._run(job)

    # ---------- screening ----------
    async def record_screening_attempt(self, alert_id: str, name_key: str, n: int) -> None:
        await self._execute(
            "INSERT INTO screening_attempts VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET n = max(n, excluded.n)",
            alert_id,
            name_key,
            n,
        )

    async def screening_attempts(self, alert_id: str, name_key: str) -> int:
        return await self._run(lambda database: _attempts_used(database, alert_id, name_key) or 0)

    async def release_screening_attempt(self, alert_id: str, name_key: str, n: int) -> None:
        def job(database: sqlite3.Connection) -> None:
            completed, _ = _results(database, alert_id, name_key)
            used = _attempts_used(database, alert_id, name_key)
            if n < 1 or used != n or (completed and completed[-1].n >= n):
                raise JournalCorrupt("Only the pending screening attempt can be released")
            database.execute(
                "UPDATE screening_attempts SET n = ? WHERE alert_id = ? AND name_key = ?", (n - 1, alert_id, name_key)
            )

        await self._run(job)

    async def save_screening_result(self, alert_id: str, attempt: Attempt, response: ScreeningSearch | None) -> None:
        def job(database: sqlite3.Connection) -> None:
            completed, answer = _results(database, alert_id, attempt.name_key)
            used = _attempts_used(database, alert_id, attempt.name_key)
            if used != attempt.n or answer is not None or (completed and completed[-1].n >= attempt.n):
                raise JournalCorrupt("A screening result must complete the current reservation once")
            database.execute(
                "INSERT INTO screening_results VALUES (?, ?, ?, ?, ?)",
                (
                    alert_id,
                    attempt.name_key,
                    attempt.n,
                    attempt.model_dump_json(),
                    None if response is None else response.model_dump_json(),
                ),
            )

        await self._run(job)

    async def load_screening_results(
        self, alert_id: str, name_key: str
    ) -> tuple[tuple[Attempt, ...], ScreeningSearch | None]:
        return await self._run(lambda database: _results(database, alert_id, name_key))

    # ---------- posting ----------
    async def mark_post_started(self, alert_id: str, draft: Draft, draft_hash: str) -> None:
        await self._execute(
            "INSERT INTO posts (alert_id, draft, draft_hash, at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT DO UPDATE SET draft = excluded.draft, draft_hash = excluded.draft_hash",
            alert_id,
            draft.model_dump_json(),
            draft_hash,
            self._now(),
        )

    async def save_receipt(self, alert_id: str, review_id: str, draft_hash: str) -> None:
        await self._execute(
            "INSERT INTO receipts VALUES (?, ?, ?, ?) "
            "ON CONFLICT DO UPDATE SET review_id = excluded.review_id, draft_hash = excluded.draft_hash",
            alert_id,
            review_id,
            draft_hash,
            self._now(),
        )

    async def mark_receipt_confirmed(self, alert_id: str) -> None:
        await self._mark(alert_id, _CONFIRMED)

    async def hold_for_operator(self, alert_id: str, why: str) -> None:
        await self._mark(alert_id, _HELD, why)

    async def record_exception(self, alert_id: str, kind: str, detail: str) -> None:
        await self._execute(
            "INSERT INTO exceptions (alert_id, kind, detail, at) VALUES (?, ?, ?, ?)",
            alert_id,
            kind,
            detail,
            self._now(),
        )

    async def posted_drafts(self) -> tuple[Draft, ...]:
        def job(database: sqlite3.Connection) -> tuple[Draft, ...]:
            rows = database.execute("SELECT draft FROM posts ORDER BY position")
            return tuple(Draft.model_validate_json(draft) for (draft,) in rows)

        return await self._run(job)

    async def unfinished_alerts(self) -> tuple[str, ...]:
        def job(database: sqlite3.Connection) -> tuple[str, ...]:
            rows = database.execute(
                "SELECT alert_id FROM seen "
                "WHERE alert_id NOT IN (SELECT alert_id FROM marks WHERE mark IN (?, ?)) "
                "AND alert_id NOT IN (SELECT alert_id FROM exceptions WHERE kind = ?) "
                "ORDER BY position",
                (_CONFIRMED, _HELD, "review_date_out_of_range"),
            )
            return tuple(alert_id for (alert_id,) in rows)

        return await self._run(job)

    async def run_state(self) -> RunState:
        def job(database: sqlite3.Connection) -> RunState:
            marks: dict[str, dict[str, tuple[str, str]]] = {}
            for alert_id, mark, detail, at in database.execute("SELECT alert_id, mark, detail, at FROM marks"):
                marks.setdefault(alert_id, {})[mark] = (at, detail)
            # In order, so the last step of an alert is the one that stays.
            steps = {
                alert_id: (step, at)
                for alert_id, step, at in database.execute("SELECT alert_id, step, at FROM steps ORDER BY position")
            }
            posts = {
                alert_id: (at, draft)
                for alert_id, at, draft in database.execute("SELECT alert_id, at, draft FROM posts")
            }
            seen = database.execute("SELECT alert_id, at FROM seen ORDER BY position").fetchall()
            exceptions = database.execute("SELECT alert_id, kind, detail, at FROM exceptions ORDER BY position")
            return RunState(
                alerts=tuple(
                    _alert_state(alert_id, at, marks.get(alert_id, {}), steps.get(alert_id), posts.get(alert_id))
                    for alert_id, at in seen
                ),
                exceptions=tuple(
                    RecordedException.model_validate({"alert_id": alert_id, "kind": kind, "detail": detail, "at": at})
                    for alert_id, kind, detail, at in exceptions
                ),
            )

        return await self._run(job)


def _alert_state(
    alert_id: str,
    first_seen: str,
    marks: Mapping[str, tuple[str, str]],
    last_step: tuple[str, str] | None,
    post: tuple[str, str] | None,
) -> AlertState:
    held_at, held_why = marks.get(_HELD, (None, None))
    step, step_at = last_step or (None, None)
    post_started, draft = post or (None, None)
    return AlertState.model_validate(
        {
            "alert_id": alert_id,
            "first_seen": first_seen,
            "started": marks.get(_STARTED, (None,))[0],
            "last_step": step,
            "last_step_at": step_at,
            "post_started": post_started,
            "receipt_confirmed": marks.get(_CONFIRMED, (None,))[0],
            "held_at": held_at,
            "held_why": held_why,
            "draft": None if draft is None else Draft.model_validate_json(draft),
        }
    )


def _attempts_used(database: sqlite3.Connection, alert_id: str, name_key: str) -> int | None:
    row = database.execute(
        "SELECT n FROM screening_attempts WHERE alert_id = ? AND name_key = ?", (alert_id, name_key)
    ).fetchone()
    return None if row is None else int(row[0])


def _results(
    database: sqlite3.Connection, alert_id: str, name_key: str
) -> tuple[tuple[Attempt, ...], ScreeningSearch | None]:
    """The completed attempts in order, and the answer. An answer ends the search, so it is on the last row."""
    rows = database.execute(
        "SELECT attempt, response FROM screening_results WHERE alert_id = ? AND name_key = ? ORDER BY n",
        (alert_id, name_key),
    ).fetchall()
    answer = rows[-1][1] if rows else None
    return (
        tuple(Attempt.model_validate_json(attempt) for attempt, _ in rows),
        None if answer is None else ScreeningSearch.model_validate_json(answer),
    )
