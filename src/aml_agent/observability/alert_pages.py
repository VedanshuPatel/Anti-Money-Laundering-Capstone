"""`trace.html` and `submissions.html`: one page each per run, with a list to pick the alert from.

Each page is one file with its data inside, so it opens from disk and loads nothing. The data holds text from outside
the bank. It can't leave its data block, the script only ever shows it as text, and the page's policy lets no other
script run and nothing be fetched or sent.
"""

import base64
import datetime as dt
import hashlib
import json
from collections.abc import Collection, Iterable, Sequence
from html import escape
from pathlib import Path

from pydantic import JsonValue

from aml_agent.contracts import AlertState, Draft, RecordedException, RunState, TraceEntry
from aml_agent.observability.signals import stopped_ids
from aml_agent.observability.summary import REVIEWER, STEP_SAVED, summarize

LONG_TEXT = 200
"""A text longer than this is kept once per page. Every alert reads the same policies, about half of a trace."""

_VIEWER = Path(__file__).parent / "viewer"
_NAV = (("operations.html", "Operations"), ("trace.html", "Trace"), ("submissions.html", "Submissions"))
_SHOWN_APART = {"alert_id", "contract_version"}


class TraceData:
    """The data of `trace.html`, kept between writes. A finished alert is read and packed once."""

    def __init__(self) -> None:
        self._places: dict[str, int] = {}
        self._texts: list[str] = []
        self._finished: dict[str, str] = {}

    def needs(self, alert_id: str) -> bool:
        """Whether this alert's trace has to be read for the next page."""
        return alert_id not in self._finished

    def pack(self, state: RunState, traces: dict[str, Sequence[TraceEntry]]) -> str:
        """The page's data as JSON. `traces` holds the entries of every alert that `needs` names."""
        stopped = stopped_ids(state)
        packed = []
        for alert in state.alerts:
            if alert.alert_id not in self._finished:
                exceptions = [item for item in state.exceptions if item.alert_id == alert.alert_id]
                text = _json(self._alert(alert, traces[alert.alert_id], exceptions, stopped))
                if alert.receipt_confirmed is None:
                    packed.append(text)
                    continue
                self._finished[alert.alert_id] = text
            packed.append(self._finished[alert.alert_id])
        return f'{{"alerts":[{",".join(packed)}],"texts":[{",".join(self._texts)}]}}'

    def _alert(
        self,
        alert: AlertState,
        entries: Sequence[TraceEntry],
        exceptions: Iterable[RecordedException],
        stopped: Collection[str],
    ) -> JsonValue:
        summary = summarize(entries)
        return {
            "id": alert.alert_id,
            "state": _state(alert, stopped),
            "why": alert.held_why,
            "disposition": alert.draft.disposition.value if alert.draft else None,
            "reasons": [reason.value for reason in alert.draft.reasons] if alert.draft else [],
            "started": alert.started.isoformat() if alert.started else None,
            "finished": alert.receipt_confirmed.isoformat() if alert.receipt_confirmed else None,
            "cost": str(summary.cost_usd),
            "exceptions": [{"kind": item.kind, "detail": item.detail} for item in exceptions],
            "entries": [self._entry(entry) for entry in entries],
        }

    def _entry(self, entry: TraceEntry) -> JsonValue:
        fields = entry.model_dump(mode="json", exclude=_SHOWN_APART)
        kept = {name: self._shared(value) for name, value in fields.items() if value is not None}
        return kept | {"type": _type(entry)}

    def _shared(self, value: JsonValue) -> JsonValue:
        """`value` with each long text replaced by its place in the page's list of texts."""
        if isinstance(value, dict):
            return {key: self._shared(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._shared(item) for item in value]
        if not isinstance(value, str) or len(value) <= LONG_TEXT:
            return value
        if value not in self._places:
            self._places[value] = len(self._texts)
            self._texts.append(_json(value))
        return {"$text": self._places[value]}


def _state(alert: AlertState, stopped: Collection[str]) -> str:
    """The operations page counts these the same way."""
    if alert.receipt_confirmed is not None:
        return "posted"
    if alert.held_at is not None:
        return "held"
    if alert.alert_id in stopped:
        return "stopped"
    return "waiting" if alert.started is None else "in progress"


def _type(entry: TraceEntry) -> str:
    if entry.prompt_id is not None:
        return "model"
    if entry.input_source == STEP_SAVED:
        return "saved"
    return "review" if entry.agent == REVIEWER else "bank"


def submissions_data(drafts: Iterable[Draft], state: RunState) -> str:
    """The data of `submissions.html`: every entry of `submissions.json` by alert ID, and the alerts with no entry."""
    entries: dict[str, JsonValue] = {draft.alert_id: draft.model_dump(mode="json") for draft in drafts}
    missing: list[JsonValue] = [alert.alert_id for alert in state.alerts if alert.alert_id not in entries]
    return _json({"alerts": [entries[alert_id] for alert_id in sorted(entries)], "missing": missing})


# ---------- the page ----------
def trace_page(data: str, run_name: str, at: dt.datetime) -> str:
    return _page("trace", "Trace", data, run_name, at)


def submissions_page(data: str, run_name: str, at: dt.datetime) -> str:
    return _page("submissions", "Submissions", data, run_name, at)


def _json(value: JsonValue) -> str:
    """JSON that can stand in a script element: with no `<` in it, no text can end the element."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _allowed(text: str) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()}'"


def _page(kind: str, title: str, data: str, run_name: str, at: dt.datetime) -> str:
    style = (_VIEWER / "viewer.css").read_text(encoding="utf-8")
    script = "".join((_VIEWER / f"{name}.js").read_text(encoding="utf-8") for name in ("common", kind))
    policy = f"default-src 'none'; script-src {_allowed(script)}; style-src {_allowed(style)}; base-uri 'none'"
    here = ' aria-current="page"'
    links = "".join(f'<a href="{path}"{here if name == title else ""}>{name}</a>' for path, name in _NAV)
    name = escape(run_name)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}: {name}</title>
<style>{style}</style>
</head>
<body>
<header>
<h1>{title}: {name}</h1>
<nav aria-label="Pages of this run">{links}</nav>
<p>Written {at.astimezone(dt.UTC):%Y-%m-%d %H:%M:%S}. All times are UTC. Reload the page to see newer work.
This page holds case data: keep it with the run folder.</p>
</header>
<div class="layout">
<aside aria-label="Alerts">
<label>Find an alert or a reason<input id="find" type="search" autocomplete="off"></label>
<label>Show<select id="show"></select></label>
<p id="count" role="status"></p>
<ul id="alerts"></ul>
</aside>
<main id="alert" tabindex="-1"></main>
</div>
<noscript>This page needs JavaScript to show an alert.</noscript>
<script type="application/json" id="data">{data}</script>
<script>{script}</script>
</body>
</html>
"""
