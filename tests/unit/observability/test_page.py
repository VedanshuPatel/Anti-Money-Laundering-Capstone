"""The generated page: what an operator reads (plan §9.3, OP-38)."""

import re
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest

from aml_agent.observability.page import render
from tests.unit.observability._runs import (
    alert_id,
    at,
    exception,
    finished,
    held,
    in_progress,
    model_call,
    report,
    review,
)


class _Tables(HTMLParser):
    """Each table's rows of cell text, by the heading above it."""

    def __init__(self, page):
        super().__init__()
        self.tables, self._heading, self._into = {}, "", None
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        if tag == "h2":
            self._heading, self._into = "", "heading"
        elif tag == "tr":
            self.tables.setdefault(self._heading, []).append([])
        elif tag in ("td", "th"):
            self.tables[self._heading][-1].append("")
            self._into = "cell"

    def handle_endtag(self, tag):
        if tag in ("h2", "td", "th"):
            self._into = None

    def handle_data(self, data):
        if self._into == "heading":
            self._heading += data
        elif self._into == "cell":
            self.tables[self._heading][-1][-1] += data


def _rows(page, heading):
    """The body rows of one table."""
    return _Tables(page).tables[heading][1:]


def _row(page, heading, first):
    return next(row for row in _rows(page, heading) if row[0] == first)


# ---------- signals ----------
def test_page_has_a_row_for_every_signal():
    found = report(finished(1))

    labels = [row[0] for row in _rows(render(found, "dev-1"), "Signals")]

    assert labels == [signal.label for signal in found.signals]


def test_page_marks_a_signal_past_its_watch_level_and_names_its_runbook():
    page = render(report(held(1)), "dev-1")

    row = _row(page, "Signals", "Drafts with no confirmed receipt")
    assert (row[1], row[3], row[4]) == (f"1{alert_id(1)}", "Act", "Runbook 3: A draft has no confirmed receipt")


def test_page_marks_a_signal_within_its_watch_level_as_ok():
    page = render(report(finished(1)), "dev-1")

    assert _row(page, "Signals", "Drafts with no confirmed receipt")[3] == "OK"


def test_page_marks_a_signal_with_nothing_to_measure_as_no_data():
    page = render(report(), "dev-1")

    assert _row(page, "Signals", "Working time, 95th percentile")[3] == "No data"


# ---------- alerts for the operator (OP-38) ----------
def test_page_puts_the_alerts_that_need_an_operator_first():
    headings = re.findall(r"<h2>([^<]+)", render(report(held(1)), "dev-1"))

    assert headings[0] == "Needs an operator"


def test_page_row_of_a_stopped_alert_says_what_the_operator_needs():
    [row] = _rows(render(report(held(1, minute=7)), "dev-1"), "Needs an operator")

    assert row == [
        alert_id(1),
        "post_unconfirmed",
        "2026-12-22 09:07:00",
        "draft",
        "Yes",
        "Runbook 3: A draft has no confirmed receipt",
    ]


def test_page_says_when_no_alert_needs_an_operator():
    assert "No alert needs an operator." in render(report(finished(1)), "dev-1")


# ---------- breakers ----------
def test_page_shows_each_breakers_state_opening_and_total_time_open():
    breakers = [
        SimpleNamespace(name="bank", state="open", opened_at=at(58), times_opened=2, seconds_open=150.0),
        SimpleNamespace(name="foundry", state="closed", opened_at=None, times_opened=0, seconds_open=0.0),
    ]

    assert _rows(render(report(breakers=breakers), "dev-1"), "Breakers") == [
        ["bank", "open", "2026-12-22 09:58:00", "2", "2.5 min"],
        ["foundry", "closed", "Never", "0", "0.0 min"],
    ]


# ---------- the other tables ----------
def test_page_shows_the_rate_of_each_reason():
    page = render(report(finished(1, reasons=["payee_authority"]), finished(2)), "dev-1")

    assert _row(page, "Escalation rate by reason", "payee_authority")[1] == "50%"


def test_page_shows_the_rejections_by_check():
    page = render(report(finished(1), traces={1: [review("facts"), review()]}), "dev-1")

    assert _rows(page, "Reviewer rejections by check") == [["facts", "1"]]


def test_page_shows_the_cost_of_each_agent():
    page = render(report(finished(1), traces={1: [model_call("0.10")]}), "dev-1")

    assert _row(page, "Work by agent, finished alerts", "documents")[6] == "USD 0.1000"


def test_page_shows_the_alerts_in_progress():
    page = render(report(in_progress(1, started=2, step="flow"), now=5), "dev-1")

    assert _rows(page, "In progress") == [[alert_id(1), "2026-12-22 09:02:00", "3.0 min", "flow"]]


def test_page_says_that_replayed_calls_cost_nothing_now():
    page = render(report(finished(1), traces={1: [model_call(replayed=True)]}), "dev-1")

    assert "1 model call was replayed" in page


# ---------- safety ----------
@pytest.mark.parametrize("where", ["alert ID", "reason", "detail", "run name"])
def test_page_shows_text_from_outside_as_text(where):
    bad = "<script>alert(1)</script>"
    exceptions = [
        exception(
            bad if where == "alert ID" else 1,
            bad if where == "reason" else "alert_failed",
            bad if where == "detail" else "",
        ),
    ]

    page = render(report(exceptions=exceptions), bad if where == "run name" else "dev-1")

    assert ("<script" in page, "&lt;script&gt;" in page) == (False, True)


def test_page_loads_nothing_from_anywhere():
    page = render(report(finished(1), held(2)), "dev-1")

    assert re.findall(r"<link|(?:src|url)\s*[=(]|@import", page) == []


def test_page_links_only_to_the_pages_beside_it():
    page = render(report(finished(1), held(2)), "dev-1")

    links = set(re.findall(r"href\s*=\s*[\"']?([^\"'#>]*)", page))
    assert links == {"trace.html", "submissions.html"}


def test_alert_links_to_its_own_trace():
    page = render(report(held(2)), "dev-1")

    assert f'href="trace.html#{alert_id(2)}"' in page
