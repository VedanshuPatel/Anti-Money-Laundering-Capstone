"""What every Journal does (docs/contracts.md section 5.3, ADR 0004). Fixture: `journal`, not yet opened."""

import pytest

from aml_agent.contracts import RunInfo, RunMismatch, SeenStatus, Step
from tests.contract.suites.samples import RUN, alert_row, draft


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

    # ---------- posting ----------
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
