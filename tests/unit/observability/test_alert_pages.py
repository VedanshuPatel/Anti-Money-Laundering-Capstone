"""The trace and submissions pages: what data they hold, and that no case text can get out of it."""

import base64
import hashlib
import json
import re

import pytest

from aml_agent.contracts import RunState, TraceEntry
from aml_agent.observability.alert_pages import (
    LONG_TEXT,
    TraceData,
    submissions_data,
    submissions_page,
    trace_page,
)
from tests.contract.suites.samples import draft
from tests.unit.observability._runs import (
    alert_id,
    at,
    bank_call,
    exception,
    finished,
    held,
    in_progress,
    model_call,
    review,
    saved,
    waiting,
)

HOSTILE = "</script><script>alert(1)</script><!--"


def _state(*alerts, exceptions=()):
    return RunState(alerts=alerts, exceptions=exceptions)


def _data(*alerts, exceptions=(), entries=()):
    state = _state(*alerts, exceptions=exceptions)
    return TraceData().pack(state, {alert.alert_id: entries for alert in alerts})


def _held_in(page):
    """The data as a browser reads it: up to the first thing that ends the element."""
    return json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script', page, re.DOTALL)[1])


# ---------- the trace ----------
@pytest.mark.parametrize(
    ("alert", "exceptions", "state"),
    [
        pytest.param(finished(1), (), "posted", id="posted"),
        pytest.param(held(1), (), "held", id="held"),
        pytest.param(in_progress(1), (exception(1, "alert_failed"),), "stopped", id="stopped"),
        pytest.param(in_progress(1), (), "in progress", id="in-progress"),
        pytest.param(waiting(1), (), "waiting", id="waiting"),
    ],
)
def test_alert_has_the_state_the_operations_page_counts(alert, exceptions, state):
    data = json.loads(_data(alert, exceptions=exceptions))

    assert [item["state"] for item in data["alerts"]] == [state]


def test_each_kind_of_entry_is_told_apart():
    entries = (bank_call(), model_call(), review(), saved("flow", {}))

    data = json.loads(_data(finished(1), entries=entries))

    assert [entry["type"] for entry in data["alerts"][0]["entries"]] == ["bank", "model", "review", "saved"]


def test_long_text_is_kept_once_for_the_whole_run():
    policy = "Follow the largest transfer. " * 20
    entries = (saved("editions", {"text": policy}), saved("editions", {"text": policy}))

    text = _data(finished(1), finished(2), entries=entries)

    assert (len(policy) > LONG_TEXT, text.count(policy)) == (True, 1)


def test_long_text_can_be_put_back_from_its_place():
    policies = ["A" * 300, "B" * 300]

    data = json.loads(_data(finished(1), entries=(saved("editions", {"texts": policies}),)))

    places = [item["$text"] for item in data["alerts"][0]["entries"][0]["output"]["texts"]]
    assert [data["texts"][place] for place in places] == policies


def test_empty_value_inside_an_answer_is_kept():
    data = json.loads(_data(finished(1), entries=(saved("documents", {"reading": None}),)))

    assert data["alerts"][0]["entries"][0]["output"] == {"reading": None}


def test_only_the_trace_of_a_finished_alert_is_not_needed_again():
    data = TraceData()

    data.pack(_state(finished(1), held(2)), {alert_id(1): (), alert_id(2): ()})

    assert (data.needs(alert_id(1)), data.needs(alert_id(2))) == (False, True)


def test_finished_alert_stays_on_a_page_written_later():
    data = TraceData()
    data.pack(_state(finished(1)), {alert_id(1): (bank_call(),)})

    later = json.loads(data.pack(_state(finished(1), waiting(2)), {alert_id(2): ()}))

    assert [(alert["id"], len(alert["entries"])) for alert in later["alerts"]] == [(alert_id(1), 1), (alert_id(2), 0)]


def test_trace_from_before_the_sent_text_was_recorded_still_loads():
    old = model_call().model_dump(mode="json", exclude={"sent"}) | {"contract_version": "1.10.0"}

    data = json.loads(_data(finished(1), entries=(TraceEntry.model_validate(old),)))

    assert "sent" not in data["alerts"][0]["entries"][0]


# ---------- the submissions ----------
def test_submissions_page_holds_each_entry_exactly_as_submitted():
    drafts = [draft(alert_id(2)), draft(alert_id(1))]

    data = json.loads(submissions_data(drafts, _state(finished(1), finished(2))))

    assert data["alerts"] == [draft(alert_id(n)).model_dump(mode="json") for n in (1, 2)]


def test_submissions_page_names_the_alerts_with_no_entry():
    data = json.loads(submissions_data([draft(alert_id(1))], _state(finished(1), waiting(2))))

    assert data["missing"] == [alert_id(2)]


# ---------- untrusted text ----------
@pytest.mark.parametrize("text", [HOSTILE, HOSTILE * 20], ids=["short", "long"])
def test_case_text_can_not_end_its_data_block(text):
    page = trace_page(_data(finished(1), entries=(saved("flow", {"name": text}),)), "dev-1", at(0))

    data = _held_in(page)

    held_text = data["alerts"][0]["entries"][0]["output"]["name"]
    assert (data["texts"][held_text["$text"]] if isinstance(held_text, dict) else held_text) == text


def test_run_name_is_escaped():
    assert HOSTILE not in submissions_page("{}", HOSTILE, at(0))


@pytest.mark.parametrize("page", [trace_page, submissions_page], ids=["trace", "submissions"])
def test_page_allows_only_its_own_script_and_loads_nothing(page):
    text = page('{"alerts":[]}', "dev-1", at(0))

    script = re.search(r"<script>(.*?)</script>", text, re.DOTALL)[1]
    wanted = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    policy = re.search(r'Content-Security-Policy" content="([^"]*)"', text)[1]
    assert (policy.startswith("default-src 'none'"), f"script-src 'sha256-{wanted}'" in policy) == (True, True)


@pytest.mark.parametrize("page", [trace_page, submissions_page], ids=["trace", "submissions"])
def test_script_never_adds_text_as_html(page):
    text = page('{"alerts":[]}', "dev-1", at(0))

    assert re.findall(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(", text) == []
