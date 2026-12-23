"""Saved journals and traces for the signal tests, written out by hand."""

import datetime as dt
from decimal import Decimal

from aml_agent.contracts import AlertState, RecordedException, RunState, Step, TraceEntry, Usage
from aml_agent.observability.signals import measure
from aml_agent.observability.summary import CODE_NOTE, REVIEWER, STEP_SAVED, WRITER_NOTE, summarize
from tests.contract.suites.samples import draft

START = dt.datetime(2026, 12, 22, 9, 0, tzinfo=dt.UTC)


def at(minutes):
    return START + dt.timedelta(minutes=minutes)


def alert_id(n):
    return f"ALR-W{n:03}"


# ---------- the journal ----------
def finished(n, *, seen=0.0, started=0.0, confirmed=1.0, reasons=(), screening="clear"):
    """A finished alert. The times are minutes after the start."""
    posted = draft(alert_id(n)).model_dump(mode="json") | {
        "disposition": "escalate" if reasons else "close",
        "reasons": list(reasons),
        "screening_result": screening,
    }
    return _alert(
        n, seen, started=at(started), step=Step.DRAFT, posted=at(confirmed), confirmed=at(confirmed), draft=posted
    )


def waiting(n, *, seen=0.0):
    return _alert(n, seen)


def in_progress(n, *, seen=0.0, started=0.0, step=None):
    return _alert(n, seen, started=at(started), step=step)


def posting(n):
    return _alert(n, 0, started=at(0), step=Step.DRAFT, posted=at(1), draft=draft(alert_id(n)))


def held(n, why="post_unconfirmed", *, minute=2.0, with_draft=True):
    post = {"posted": at(1), "draft": draft(alert_id(n))} if with_draft else {}
    return _alert(n, 0, started=at(0), step=Step.DRAFT, held=(at(minute), why), **post)


def _alert(n, seen, *, started=None, step=None, posted=None, confirmed=None, draft=None, held=(None, None)):
    return AlertState.model_validate(
        {
            "alert_id": alert_id(n),
            "first_seen": at(seen),
            "started": started,
            "last_step": step,
            "last_step_at": started if step else None,
            "post_started": posted,
            "receipt_confirmed": confirmed,
            "held_at": held[0],
            "held_why": held[1],
            "draft": draft,
        }
    )


def exception(n, kind, detail="", *, minute=3.0):
    return RecordedException(alert_id=n if isinstance(n, str) else alert_id(n), kind=kind, detail=detail, at=at(minute))


# ---------- traces ----------
def _entry(**fields):
    base = {"alert_id": alert_id(1), "step": "draft", "agent": "flow", "input_source": "", "output": None}
    return TraceEntry.model_validate(base | {"started_at": START, "duration_ms": 0, "retries": 0} | fields)


def bank_call(agent="flow", *, start=0.0, seconds=1.0, retries=0):
    started = START + dt.timedelta(seconds=start)
    return _entry(
        agent=agent, input_source="get_account A", started_at=started, duration_ms=seconds * 1000, retries=retries
    )


def model_call(cost="0.10", *, agent="documents", fallback=False, error=None, replayed=False):
    answered = {"usage": Usage(input_tokens=10, output_tokens=1), "fallback": fallback, "replayed": replayed}
    return _entry(
        agent=agent,
        prompt_id="document_facts",
        error=error,
        cost_usd=None if cost is None or error else Decimal(cost),
        **({} if error else answered),
    )


def review(*refused_by, code_built=False):
    failures = [{"check": check, "field": "narrative", "detail": "x"} for check in refused_by]
    return _entry(
        agent=REVIEWER,
        input_source=CODE_NOTE if code_built else WRITER_NOTE,
        output={"passed": not failures, "failures": failures},
    )


def saved(step, output):
    return _entry(agent="pipeline", step=step, input_source=STEP_SAVED, output=output)


def failed_check(code="flow_incomplete"):
    return saved("decision", {"failed_checks": [{"code": code, "subject_id": "X"}]})


def second_read(*, agrees):
    return saved("second_reads", {"reads": [{"source_id": "DOC-1", "agrees": agrees, "fields": []}]})


# ---------- the report ----------
def report(*alerts, exceptions=(), traces=None, breakers=(), now=60.0):
    """`traces` is keyed by the alert's number."""
    keyed = {alert_id(n): summarize(entries) for n, entries in (traces or {}).items()}
    return measure(RunState(alerts=alerts, exceptions=exceptions), keyed, breakers=breakers, now=at(now))
