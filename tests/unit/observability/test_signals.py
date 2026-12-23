"""The signals of plan §9.3, from saved journals and traces."""

import re
from decimal import Decimal
from types import SimpleNamespace

import pytest

from aml_agent.observability.signals import RUNBOOKS
from tests.contract._docs import REPO_ROOT
from tests.unit.observability._runs import (
    alert_id,
    at,
    exception,
    failed_check,
    finished,
    held,
    in_progress,
    model_call,
    posting,
    report,
    review,
    saved,
    second_read,
    waiting,
)


def _many(count, first=1, **fields):
    """Finished alerts, one a minute, so their order is their number."""
    return [finished(n, confirmed=n, **fields) for n in range(first, first + count)]


# ---------- times ----------
def test_completion_time_is_the_95th_percentile_from_first_seen_to_receipt_confirmed():
    alerts = [finished(n, seen=0, started=n, confirmed=n + 1) for n in range(1, 21)]

    assert report(*alerts).signal("completion_time").value == 20


def test_completion_time_of_a_few_alerts_is_the_slowest():
    alerts = [finished(n, seen=0, confirmed=n) for n in (1, 2, 3)]

    assert report(*alerts).signal("completion_time").value == 3


def test_working_time_is_the_95th_percentile_from_started_to_receipt_confirmed():
    alerts = [finished(n, seen=0, started=100, confirmed=100 + n) for n in range(1, 21)]

    assert report(*alerts).signal("working_time").value == 19


@pytest.mark.parametrize(
    ("minutes", "past"), [pytest.param(10, False, id="at-the-target"), pytest.param(10.1, True, id="over-it")]
)
def test_working_time_is_past_its_watch_level_over_ten_minutes(minutes, past):
    alert = finished(1, seen=0, started=50, confirmed=50 + minutes)

    assert report(alert).signal("working_time").past is past


def test_time_waiting_in_the_queue_never_breaks_the_ten_minute_target():
    alert = finished(1, seen=0, started=44, confirmed=45)

    assert report(alert).signal("completion_time").past is False


def test_pickup_time_is_from_first_seen_to_started():
    assert report(in_progress(1, seen=2, started=9)).signal("pickup_time").value == 7


def test_queue_time_is_from_the_first_alert_seen_to_the_last_receipt():
    alerts = finished(1, seen=5, confirmed=20), finished(2, seen=6, confirmed=52)

    assert (report(*alerts).signal("queue_time").value, report(*alerts).signal("queue_time").past) == (47, True)


def test_times_with_no_finished_alert_are_not_known():
    assert report(waiting(1)).signal("completion_time").value is None


# ---------- waiting ----------
def test_oldest_waiting_is_the_longest_time_since_an_unfinished_alert_was_seen():
    found = report(finished(1), in_progress(2, seen=20), waiting(3, seen=40), now=51).signal("oldest_waiting")

    assert (found.value, found.past) == (31, True)


def test_oldest_waiting_leaves_out_an_alert_that_is_held():
    assert report(held(1), now=500).signal("oldest_waiting").value is None


def test_report_lists_the_alerts_in_progress_with_their_last_finished_step():
    found = report(in_progress(1, step="flow"), waiting(2), finished(3)).in_progress

    assert [(alert.alert_id, alert.last_step) for alert in found] == [(alert_id(1), "flow")]


# ---------- screening ----------
def test_screening_unavailable_share_covers_the_last_20_alerts():
    old, recent = _many(10, screening="unavailable"), _many(17, first=11)
    bad = _many(3, first=28, screening="unavailable")

    found = report(*old, *recent, *bad).signal("screening_unavailable")

    assert (found.value, found.past) == (0.15, True)


def test_last_20_alerts_are_the_last_to_finish_not_the_last_seen():
    slow = finished(1, confirmed=99, screening="unavailable")

    assert report(slow, *_many(25, first=2)).signal("screening_unavailable").value == 0.05


def test_screening_unavailable_at_its_watch_level_is_not_past_it():
    alerts = [*_many(18), *_many(2, first=19, screening="unavailable")]

    assert report(*alerts).signal("screening_unavailable").past is False


# ---------- failed checks and disagreements ----------
def test_failed_checks_share_counts_an_alert_once():
    traces = {1: [failed_check(), second_read(agrees=False)], 2: [second_read(agrees=True)]}

    assert report(finished(1), finished(2), traces=traces).signal("failed_checks").value == 0.5


# ---------- escalation by reason ----------
def _rate(found, code):
    return next(rate for rate in found.reasons if rate.code == code)


def test_reason_rate_covers_every_finished_alert():
    found = report(finished(1, reasons=["payee_authority"]), finished(2), finished(3), finished(4))

    assert _rate(found, "payee_authority").overall == 0.25


def test_reason_whose_rate_doubles_against_the_run_so_far_is_flagged():
    earlier = [*_many(4, reasons=["payee_authority"]), *_many(16, first=5)]
    recent = [*_many(8, first=21, reasons=["payee_authority"]), *_many(12, first=29)]

    rate = _rate(report(*earlier, *recent), "payee_authority")

    assert (rate.earlier, rate.recent, rate.doubled) == (0.2, 0.4, True)


def test_reason_whose_rate_rises_by_less_than_double_is_not_flagged():
    earlier = [*_many(4, reasons=["payee_authority"]), *_many(16, first=5)]
    recent = [*_many(7, first=21, reasons=["payee_authority"]), *_many(13, first=28)]

    assert _rate(report(*earlier, *recent), "payee_authority").doubled is False


def test_reason_seen_only_in_the_last_alerts_is_flagged_from_the_third():
    recent = [*_many(3, first=21, reasons=["funnel_activity"]), *_many(17, first=24)]

    assert _rate(report(*_many(20), *recent), "funnel_activity").doubled is True


def test_reason_that_one_or_two_alerts_carry_is_not_flagged():
    recent = [*_many(2, first=21, reasons=["funnel_activity"]), *_many(18, first=23)]

    assert _rate(report(*_many(20), *recent), "funnel_activity").doubled is False


def test_reason_is_not_judged_before_20_earlier_alerts():
    recent = _many(20, first=20, reasons=["funnel_activity"])

    assert _rate(report(*_many(19), *recent), "funnel_activity").doubled is False


def test_signal_names_the_reasons_that_doubled():
    recent = [*_many(3, first=21, reasons=["funnel_activity"]), *_many(17, first=24)]

    found = report(*_many(20), *recent).signal("reason_rate")

    assert (found.past, found.about) == (True, "funnel_activity")


# ---------- cost ----------
def test_cost_per_alert_is_the_average_of_the_sums_of_each_trace():
    traces = {1: [model_call("0.10"), model_call("0.20")], 2: [model_call("0.50")]}

    assert report(finished(1), finished(2), traces=traces).signal("cost_per_alert").value == Decimal("0.40")


def test_cost_per_alert_rolls_over_the_last_20_alerts():
    traces = {1: [model_call("100")]} | {n: [model_call("0.41")] for n in range(2, 22)}

    found = report(*_many(21), traces=traces).signal("cost_per_alert")

    assert (found.value, found.past) == (Decimal("0.41"), True)


def test_cost_with_no_priced_call_is_not_known():
    assert report(finished(1), traces={1: [model_call(None)]}).signal("cost_per_alert").value is None


def test_cost_says_how_many_calls_it_leaves_out():
    traces = {1: [model_call("0.10"), model_call(None)]}

    assert "1 of 2 model calls" in report(finished(1), traces=traces).signal("cost_per_alert").about


def test_cost_of_the_run_includes_alerts_that_never_finished():
    traces = {1: [model_call("0.10")], 2: [model_call("0.30")]}

    assert report(finished(1), in_progress(2), traces=traces).cost_usd == Decimal("0.40")


# ---------- notes and reviews ----------
def test_code_built_notes_share_covers_the_whole_run():
    traces = {n: [review(code_built=n == 1)] for n in range(1, 26)}

    found = report(*_many(25), traces=traces).signal("code_built_notes")

    assert (found.value, found.past) == (0.04, False)


def test_code_built_notes_over_five_percent_are_past_the_watch_level():
    traces = {n: [review(code_built=n == 1)] for n in range(1, 20)}

    assert report(*_many(19), traces=traces).signal("code_built_notes").past is True


def test_reviewer_rejections_are_counted_by_check():
    traces = {1: [review("facts"), review()], 2: [review("facts", "quotes"), review()]}

    assert dict(report(finished(1), finished(2), traces=traces).rejections) == {"facts": 2, "quotes": 1}


def test_fallback_share_is_of_every_model_call_answered():
    traces = {1: [model_call(), model_call(), model_call(), model_call(fallback=True)]}

    assert report(finished(1), traces=traces).signal("fallback_share").value == 0.25


# ---------- receipts ----------
def test_draft_with_no_confirmed_receipt_is_listed():
    found = report(finished(1), held(2)).signal("no_receipt")

    assert (found.value, found.about, found.past) == (1, alert_id(2), True)


def test_draft_that_is_being_posted_is_listed_but_is_not_past_the_watch_level():
    found = report(posting(1)).signal("no_receipt")

    assert (found.value, found.past) == (1, False)


def test_alert_held_before_a_draft_was_posted_has_no_receipt_to_wait_for():
    assert report(held(1, "alert_changed", with_draft=False)).signal("no_receipt").value == 0


# ---------- alerts that need an operator (OP-38) ----------
def test_stopped_alert_has_one_row_with_its_reason_step_entry_and_runbook():
    [row] = report(held(1, "post_unconfirmed", minute=7)).needs_operator

    assert (row.alert_id, row.reason, row.at, row.last_step, row.has_entry, row.runbooks) == (
        alert_id(1),
        "post_unconfirmed",
        at(7),
        "draft",
        True,
        (3,),
    )


@pytest.mark.parametrize(
    ("kind", "runbook"),
    [("review_date_out_of_range", 10), ("alert_failed", 10), ("queue_row_unreadable", 10), ("queue_row_changed", 12)],
)
def test_exception_gives_the_alert_a_row_with_its_runbook(kind, runbook):
    [row] = report(in_progress(1), exceptions=[exception(1, kind)]).needs_operator

    assert (row.reason, row.runbooks, row.has_entry) == (kind, (runbook,), False)


def test_alert_with_two_exceptions_has_one_row_that_names_both():
    exceptions = [exception(1, "queue_row_changed", minute=3), exception(1, "alert_failed", minute=5)]

    [row] = report(in_progress(1), exceptions=exceptions).needs_operator

    assert (row.reason, row.at, row.runbooks) == ("queue_row_changed, alert_failed", at(5), (12, 10))


def test_same_exception_from_two_starts_is_named_once():
    exceptions = [exception(1, "alert_failed", minute=3), exception(1, "alert_failed", minute=5)]

    assert [row.reason for row in report(in_progress(1), exceptions=exceptions).needs_operator] == ["alert_failed"]


def test_alert_that_failed_once_and_then_finished_needs_nobody():
    assert report(finished(1), exceptions=[exception(1, "alert_failed")]).needs_operator == ()


def test_finished_alert_whose_queue_row_changed_still_needs_an_operator():
    found = report(finished(1), exceptions=[exception(1, "queue_row_changed")])

    assert [row.reason for row in found.needs_operator] == ["queue_row_changed"]


def test_finished_alert_whose_queue_row_changed_still_counts_in_the_figures():
    found = report(finished(1, confirmed=4), exceptions=[exception(1, "queue_row_changed")])

    assert found.signal("completion_time").value == 4


def test_queue_row_that_could_not_be_read_has_a_row_with_no_step():
    [row] = report(exceptions=[exception("ALR-BAD", "queue_row_unreadable", "review_date")]).needs_operator

    assert (row.alert_id, row.detail, row.last_step) == ("ALR-BAD", "review_date", None)


def test_stopped_alerts_are_left_out_of_the_escalation_rate():
    found = report(finished(1, reasons=["payee_authority"]), held(2))

    assert _rate(found, "payee_authority").overall == 1


def test_stopped_alert_is_not_shown_as_in_progress():
    assert report(in_progress(1), exceptions=[exception(1, "review_date_out_of_range")]).in_progress == ()


def test_alert_whose_queue_row_changed_goes_on_and_is_still_in_progress():
    found = report(in_progress(1), exceptions=[exception(1, "queue_row_changed")])

    assert ([alert.alert_id for alert in found.in_progress], found.stopped) == ([alert_id(1)], 0)


def test_report_counts_the_alerts_that_stopped():
    exceptions = [exception(1, "queue_row_changed"), exception(2, "alert_failed")]

    assert report(finished(1), in_progress(2), held(3), waiting(4), exceptions=exceptions).stopped == 2


def test_changed_queue_rows_have_their_own_signal():
    found = report(finished(1), held(2, "alert_changed"), exceptions=[exception(1, "queue_row_changed")])

    assert (found.signal("row_changed").value, found.signal("exceptions").value) == (2, 0)


def test_operational_exceptions_are_counted_by_alert():
    found = report(in_progress(1), exceptions=[exception(1, "alert_failed")]).signal("exceptions")

    assert (found.value, found.past, found.about) == (1, True, alert_id(1))


# ---------- policy text ----------
def test_policy_whose_text_differs_is_named():
    editions = {"result": {"editions": [{"policy_id": "POL-B", "status": "changed"}]}}
    traces = {1: [saved("editions", editions)], 2: [saved("editions", editions)]}

    found = report(finished(1), finished(2), traces=traces).signal("policy_text")

    assert (found.value, found.about, found.past) == (1, "POL-B changed", True)


# ---------- breakers ----------
def _breaker(state="open", opened=58.5, name="bank"):
    return SimpleNamespace(name=name, state=state, opened_at=at(opened), times_opened=1, seconds_open=90.0)


@pytest.mark.parametrize(
    ("breaker", "past"),
    [
        pytest.param(_breaker(opened=57.9), True, id="open-over-two-minutes"),
        pytest.param(_breaker(opened=58), False, id="open-for-two-minutes"),
        pytest.param(_breaker("half_open", opened=50), True, id="probing"),
        pytest.param(_breaker("closed", opened=10), False, id="closed-again"),
    ],
)
def test_breaker_is_past_its_watch_level_when_open_over_two_minutes(breaker, past):
    assert report(breakers=[breaker], now=60).signal("breaker_open").past is past


def test_report_keeps_every_breaker():
    breakers = [_breaker(name="bank"), _breaker("closed", name="foundry")]

    assert [breaker.name for breaker in report(breakers=breakers).breakers] == ["bank", "foundry"]


# ---------- agents ----------
def test_agent_cost_is_the_average_over_the_finished_alerts_it_worked_on():
    traces = {1: [model_call("0.10")], 2: [model_call("0.30")], 3: [model_call("9")]}

    [agent] = report(finished(1), finished(2), in_progress(3), traces=traces).agents

    assert (agent.name, agent.alerts, agent.mean_cost_usd) == ("documents", 2, Decimal("0.20"))


# ---------- runbooks ----------
def test_every_signal_with_a_watch_level_names_a_runbook():
    missing = [signal.key for signal in report().signals if signal.watch and signal.runbook not in RUNBOOKS]

    assert missing == []


def test_runbooks_named_on_the_page_are_those_in_the_document():
    text = (REPO_ROOT / "docs" / "runbooks.md").read_text(encoding="utf-8")

    assert {int(n): title for n, title in re.findall(r"^## (\d+)\. (.+)$", text, flags=re.MULTILINE)} == RUNBOOKS
