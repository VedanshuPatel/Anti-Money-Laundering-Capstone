"""What every Journal does (docs/contracts.md section 5.3, ADR 0004). Fixture: `journal`, not yet opened."""

import pytest

from aml_agent.contracts import JournalCorrupt, RunInfo, RunMismatch, RunState, SeenStatus, Step
from tests.contract.suites.samples import RUN, alert_row, answer, attempt, draft

ALERT = "ALR-W001"
NAME = "corran mills"


class JournalSuite:
    # ---------- the run ----------
    async def test_journal_reopens_the_same_run(self, journal):
        await journal.open_run(RUN)

        await journal.open_run(RUN)

        assert await journal.unfinished_alerts() == ()

    async def test_journal_refuses_another_service_url(self, journal):
        await journal.open_run(RUN)

        with pytest.raises(RunMismatch):
            await journal.open_run(RUN.model_copy(update={"service_url": "http://10.0.0.9:8765"}))

    async def test_journal_refuses_another_dataset(self, journal):
        await journal.open_run(RUN)

        with pytest.raises(RunMismatch):
            await journal.open_run(RunInfo(run_name=RUN.run_name, service_url=RUN.service_url, dataset="other"))

    async def test_journal_refuses_another_image(self, journal):
        await journal.open_run(RUN.model_copy(update={"image_digest": "sha256:" + "a" * 64}))

        with pytest.raises(RunMismatch):
            await journal.open_run(RUN.model_copy(update={"image_digest": "sha256:" + "b" * 64}))

    async def test_journal_reopens_a_run_when_no_image_is_named(self, journal):
        await journal.open_run(RUN.model_copy(update={"image_digest": "sha256:" + "a" * 64}))

        await journal.open_run(RUN)

        assert await journal.unfinished_alerts() == ()

    # ---------- seen alerts ----------
    async def test_record_seen_first_time_is_new(self, journal):
        await journal.open_run(RUN)

        assert await journal.record_seen(alert_row()) is SeenStatus.NEW

    async def test_record_seen_same_row_again_is_unchanged(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())

        assert await journal.record_seen(alert_row()) is SeenStatus.UNCHANGED

    async def test_record_seen_row_with_new_values_is_changed(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())

        assert await journal.record_seen(alert_row(review_date="2026-06-11")) is SeenStatus.CHANGED

    async def test_seen_alerts_of_a_new_run_are_none(self, journal):
        await journal.open_run(RUN)

        assert await journal.seen_alerts() == ()

    async def test_seen_alerts_include_an_alert_that_is_finished(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row("ALR-W002"))
        await journal.record_seen(alert_row("ALR-W001"))

        await journal.mark_receipt_confirmed("ALR-W002")

        assert await journal.seen_alerts() == ("ALR-W002", "ALR-W001")

    # ---------- steps ----------
    async def test_load_progress_of_a_new_alert_has_no_step(self, journal):
        await journal.open_run(RUN)

        assert (await journal.load_progress("ALR-W001")).last_step is None

    async def test_load_progress_returns_the_last_saved_step(self, journal):
        await journal.open_run(RUN)
        await journal.save_step("ALR-W001", Step.EDITIONS, {"n": 1}, {"nodes": []})
        await journal.save_step("ALR-W001", Step.FLOW, {"n": 2}, {"nodes": [1]})

        assert (await journal.load_progress("ALR-W001")).last_step is Step.FLOW

    async def test_load_progress_returns_every_saved_findings(self, journal):
        await journal.open_run(RUN)
        await journal.save_step("ALR-W001", Step.EDITIONS, {"n": 1}, {"nodes": []})
        await journal.save_step("ALR-W001", Step.FLOW, {"n": 2}, {"nodes": [1]})

        progress = await journal.load_progress("ALR-W001")

        assert dict(progress.findings) == {Step.EDITIONS: {"n": 1}, Step.FLOW: {"n": 2}}

    async def test_load_progress_returns_the_latest_graph_snapshot(self, journal):
        await journal.open_run(RUN)
        await journal.save_step("ALR-W001", Step.EDITIONS, {"n": 1}, {"nodes": []})
        await journal.save_step("ALR-W001", Step.FLOW, {"n": 2}, {"nodes": [1]})

        assert (await journal.load_progress("ALR-W001")).graph_snapshot == {"nodes": [1]}

    async def test_load_progress_never_returns_another_alerts_findings(self, journal):
        await journal.open_run(RUN)
        await journal.save_step("ALR-W001", Step.FLOW, {"marker": "first"}, {"nodes": []})

        assert dict((await journal.load_progress("ALR-W002")).findings) == {}

    async def test_saved_findings_do_not_change_when_the_payload_changes_afterwards(self, journal):
        await journal.open_run(RUN)
        payload = {"path": ["ENT-1"]}
        await journal.save_step("ALR-W001", Step.FLOW, payload, {"nodes": []})

        payload["path"].append("ENT-2")

        assert (await journal.load_progress("ALR-W001")).findings[Step.FLOW] == {"path": ["ENT-1"]}

    # ---------- screening attempts ----------
    async def test_screening_attempts_start_at_zero(self, journal):
        await journal.open_run(RUN)

        assert await journal.screening_attempts("ALR-W001", "corran mills") == 0

    async def test_screening_attempts_count_the_attempts_recorded(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt("ALR-W001", "corran mills", 1)
        await journal.record_screening_attempt("ALR-W001", "corran mills", 2)

        assert await journal.screening_attempts("ALR-W001", "corran mills") == 2

    async def test_screening_attempts_are_kept_per_alert(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt("ALR-W001", "corran mills", 1)

        assert await journal.screening_attempts("ALR-W002", "corran mills") == 0

    async def test_screening_attempts_are_kept_per_name(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 1)

        assert await journal.screening_attempts(ALERT, "vale harbor") == 0

    async def test_screening_attempts_never_go_down_when_an_earlier_number_is_recorded(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 2)

        await journal.record_screening_attempt(ALERT, NAME, 1)

        assert await journal.screening_attempts(ALERT, NAME) == 2

    # ---------- an unsent search (OP-48) ----------
    async def test_release_screening_attempt_gives_its_number_back(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 1)
        await journal.record_screening_attempt(ALERT, NAME, 2)

        await journal.release_screening_attempt(ALERT, NAME, 2)

        assert await journal.screening_attempts(ALERT, NAME) == 1

    async def test_release_screening_attempt_never_recorded_is_refused(self, journal):
        await journal.open_run(RUN)

        with pytest.raises(JournalCorrupt):
            await journal.release_screening_attempt(ALERT, NAME, 1)

    async def test_release_screening_attempt_before_the_last_is_refused(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 1)
        await journal.record_screening_attempt(ALERT, NAME, 2)

        with pytest.raises(JournalCorrupt):
            await journal.release_screening_attempt(ALERT, NAME, 1)

    async def test_release_screening_attempt_with_a_saved_result_is_refused(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 1)
        await journal.save_screening_result(ALERT, attempt(1, 503), None)

        with pytest.raises(JournalCorrupt):
            await journal.release_screening_attempt(ALERT, NAME, 1)

    # ---------- screening results ----------
    async def test_load_screening_results_of_a_name_never_searched_is_empty(self, journal):
        await journal.open_run(RUN)

        assert await journal.load_screening_results(ALERT, NAME) == ((), None)

    async def test_load_screening_results_returns_each_attempt_in_order_with_the_answer(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 1)
        await journal.save_screening_result(ALERT, attempt(1, 503), None)
        await journal.record_screening_attempt(ALERT, NAME, 2)
        await journal.save_screening_result(ALERT, attempt(2), answer())

        assert await journal.load_screening_results(ALERT, NAME) == ((attempt(1, 503), attempt(2)), answer())

    async def test_load_screening_results_never_returns_another_alerts_answer(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 1)
        await journal.save_screening_result(ALERT, attempt(1), answer())

        assert await journal.load_screening_results("ALR-W002", NAME) == ((), None)

    async def test_save_screening_result_of_an_attempt_never_recorded_is_refused(self, journal):
        await journal.open_run(RUN)

        with pytest.raises(JournalCorrupt):
            await journal.save_screening_result(ALERT, attempt(1), answer())

    async def test_save_screening_result_twice_for_one_attempt_is_refused(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 1)
        await journal.save_screening_result(ALERT, attempt(1, 503), None)

        with pytest.raises(JournalCorrupt):
            await journal.save_screening_result(ALERT, attempt(1), answer())

    async def test_save_screening_result_after_an_answer_is_refused(self, journal):
        await journal.open_run(RUN)
        await journal.record_screening_attempt(ALERT, NAME, 1)
        await journal.save_screening_result(ALERT, attempt(1), answer())
        await journal.record_screening_attempt(ALERT, NAME, 2)

        with pytest.raises(JournalCorrupt):
            await journal.save_screening_result(ALERT, attempt(2), answer())

    # ---------- posting ----------
    async def test_posted_drafts_come_back_in_the_order_posted(self, journal):
        await journal.open_run(RUN)
        await journal.mark_post_started("ALR-W002", draft("ALR-W002"), "hash-2")
        await journal.mark_post_started("ALR-W001", draft("ALR-W001"), "hash-1")

        assert await journal.posted_drafts() == (draft("ALR-W002"), draft("ALR-W001"))

    async def test_posted_drafts_include_a_draft_whose_post_started(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())
        await journal.mark_post_started("ALR-W001", draft(), "hash-1")

        assert await journal.posted_drafts() == (draft(),)

    async def test_posted_drafts_leave_out_an_alert_never_posted(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())

        assert await journal.posted_drafts() == ()

    # ---------- resuming ----------
    async def test_unfinished_alerts_list_seen_alerts_in_the_order_seen(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row("ALR-W002"))
        await journal.record_seen(alert_row("ALR-W001"))

        assert await journal.unfinished_alerts() == ("ALR-W002", "ALR-W001")

    async def test_unfinished_alerts_leave_out_an_alert_whose_receipt_is_confirmed(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())
        await journal.mark_started("ALR-W001")
        await journal.mark_post_started("ALR-W001", draft(), "hash-1")
        await journal.save_receipt("ALR-W001", "rev_000000000001", "hash-1")

        await journal.mark_receipt_confirmed("ALR-W001")

        assert await journal.unfinished_alerts() == ()

    async def test_unfinished_alerts_keep_an_alert_posted_without_a_receipt(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())
        await journal.mark_post_started("ALR-W001", draft(), "hash-1")

        assert await journal.unfinished_alerts() == ("ALR-W001",)

    async def test_unfinished_alerts_leave_out_an_alert_held_for_the_operator(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())

        await journal.hold_for_operator("ALR-W001", "post_unconfirmed")

        assert await journal.unfinished_alerts() == ()

    async def test_unfinished_alerts_leave_out_an_alert_stopped_for_out_of_range_review_date(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())

        await journal.record_exception("ALR-W001", "review_date_out_of_range", "No procedure is in force")

        assert await journal.unfinished_alerts() == ()

    async def test_unfinished_alerts_keep_an_alert_with_a_non_stopping_exception(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())

        await journal.record_exception("ALR-W001", "alert_failed", "Temporary error")

        assert await journal.unfinished_alerts() == ("ALR-W001",)

    # ---------- the state of the run ----------
    async def test_run_state_of_a_new_run_is_empty(self, journal):
        await journal.open_run(RUN)

        assert await journal.run_state() == RunState(alerts=(), exceptions=())

    async def test_run_state_lists_alerts_in_the_order_first_seen(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row("ALR-W002"))
        await journal.record_seen(alert_row("ALR-W001"))

        assert [alert.alert_id for alert in (await journal.run_state()).alerts] == ["ALR-W002", "ALR-W001"]

    async def test_run_state_of_an_alert_only_seen_has_no_other_time(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())

        [alert] = (await journal.run_state()).alerts

        assert _reached(alert) == {"first_seen"}

    async def test_run_state_of_a_finished_alert_has_each_time_and_its_draft(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())
        await journal.mark_started(ALERT)
        await journal.save_step(ALERT, Step.EDITIONS, {}, {})
        await journal.save_step(ALERT, Step.FLOW, {}, {})
        await journal.mark_post_started(ALERT, draft(), "hash-1")
        await journal.mark_receipt_confirmed(ALERT)

        [alert] = (await journal.run_state()).alerts

        assert (_reached(alert), alert.last_step, alert.draft) == (
            {"first_seen", "started", "last_step_at", "post_started", "receipt_confirmed"},
            Step.FLOW,
            draft(),
        )

    async def test_run_state_of_a_held_alert_says_why(self, journal):
        await journal.open_run(RUN)
        await journal.record_seen(alert_row())
        await journal.hold_for_operator(ALERT, "post_unconfirmed")

        [alert] = (await journal.run_state()).alerts

        assert (_reached(alert), alert.held_why) == ({"first_seen", "held_at"}, "post_unconfirmed")

    async def test_run_state_keeps_every_exception_in_the_order_recorded(self, journal):
        await journal.open_run(RUN)
        await journal.record_exception("ALR-W002", "alert_failed", "BadRequest")
        await journal.record_exception("none", "queue_row_unreadable", "alert_id")

        found = [(item.alert_id, item.kind, item.detail) for item in (await journal.run_state()).exceptions]

        assert found == [("ALR-W002", "alert_failed", "BadRequest"), ("none", "queue_row_unreadable", "alert_id")]


def _reached(alert):
    """The names of the times that are set."""
    times = ("first_seen", "started", "last_step_at", "post_started", "receipt_confirmed", "held_at")
    return {name for name in times if getattr(alert, name) is not None}
