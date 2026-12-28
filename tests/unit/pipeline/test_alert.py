"""One alert through every step, and a restart after any of them (plan §3.2)."""

import asyncio

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient
from aml_agent.adapters.store.sqlite_journal import open_journal
from aml_agent.contracts import (
    Disposition,
    GuardrailViolation,
    ModelUnavailable,
    ServiceUnavailable,
    Step,
    SubjectRole,
)
from aml_agent.observability.summary import CODE_NOTE, REVIEWER, WRITER_NOTE
from aml_agent.pipeline.posting import Outcome
from tests.contract.suites.samples import alert_row
from tests.unit.agents._articles import story
from tests.unit.agents._flow_worlds import Case
from tests.unit.pipeline._cases import (
    ALERT,
    OTHER,
    REFUSED,
    Run,
    StandInReviewer,
    Stopped,
    StoppingJournal,
    StopsInOwnership,
    StopsInScreening,
    answers,
    reading,
    world,
)
from tests.unit.policy._config import live_policies
from tests.unit.policy._facts import rulings

STAGES = {
    Step.EDITIONS: 2,
    Step.FLOW: 3,
    Step.OWNERSHIP: 4,
    Step.DOCUMENTS: 4,
    Step.SCREENING: 5,
    Step.FUNNEL_ACTIVITY: 5,
    Step.DECISION: 6,
    Step.POLICY_REVIEW: 7,
    Step.SECOND_READS: 8,
    Step.DRAFT: 9,
}


async def _stop_after(step, bank=None):
    """A run that stopped just after `step` was saved, and its journal."""
    run = Run(bank, journal=StoppingJournal(step))
    with pytest.raises(Stopped):
        await run.start()
    return run


# ---------- the steps in order ----------
async def test_run_saves_the_steps_in_the_order_of_the_plan():
    run = Run(journal=StoppingJournal())

    await run.start()

    stages = [STAGES[step] for _, step in run.journal.saved]
    assert stages == sorted(STAGES.values())


async def test_run_ends_with_the_review_confirmed():
    assert await Run().start() is Outcome.POSTED


async def test_run_that_ends_leaves_no_unfinished_alert():
    run = Run()
    await run.journal.record_seen(alert_row())

    await run.start()

    assert await run.journal.unfinished_alerts() == ()


async def test_run_saves_the_graph_with_the_flow_step():
    run = await _stop_after(Step.FLOW)

    assert (await run.journal.load_progress(ALERT)).graph_snapshot["graph"] == {"alert_id": ALERT}


async def test_run_that_escalates_reads_nothing_twice():
    run = Run(model=FakeModelClient(answers("inconsistent")))

    await run.start()

    assert Step.SECOND_READS not in (await run.journal.load_progress(ALERT)).findings


async def test_run_with_too_few_credits_asks_for_no_comparison():
    run = Run(FakeBankGateway(world(credits=3)))

    await run.start()

    assert "funnel_activity" not in [call.prompt.prompt_id for call in run.model.calls]


async def test_run_tells_the_writer_when_the_second_read_differs():
    run = Run(
        model=FakeModelClient(answers(second=reading(kind="customer_explanation", stated_purpose="supplier_invoice")))
    )

    await run.start()

    facts, _ = run.writer.given[0]
    assert [(item.source_id, item.agrees, item.fields) for item in facts.second_reads] == [
        ("DOC-000001", False, ("stated_purpose",)),
        ("MED-00001", True, ()),
    ]


async def test_run_escalates_when_second_document_read_changes_decision_to_escalate():
    run = Run(
        model=FakeModelClient(answers(second=reading(kind="customer_explanation", stated_purpose="supplier_invoice")))
    )

    await run.start()

    assert [draft.disposition for draft in await run.journal.posted_drafts()] == [Disposition.ESCALATE]


async def test_run_closes_when_second_document_read_differs_but_both_reads_close():
    run = Run(model=FakeModelClient(answers(second=reading(kind="customer_explanation"))))

    await run.start()

    assert [draft.disposition for draft in await run.journal.posted_drafts()] == [Disposition.CLOSE]


async def test_run_marks_harmless_second_document_read_difference_as_agreeing():
    run = Run(model=FakeModelClient(answers(second=reading(kind="customer_explanation"))))

    await run.start()

    facts, _ = run.writer.given[0]
    assert [(item.source_id, item.agrees, item.fields) for item in facts.second_reads] == [
        ("DOC-000001", True, ()),
        ("MED-00001", True, ()),
    ]


async def test_run_escalates_when_second_document_read_fails():
    run = Run(model=FakeModelClient(answers(second=ModelUnavailable("down"))))

    await run.start()

    assert [draft.disposition for draft in await run.journal.posted_drafts()] == [Disposition.ESCALATE]


async def test_run_closes_when_second_article_read_differs_but_both_reads_close():
    from tests.unit.pipeline._cases import ARTICLE_OF

    harmless_second = ARTICLE_OF["MED-00001"].model_copy(
        update={"jurisdiction": ARTICLE_OF["MED-00001"].jurisdiction.model_copy(update={"value": None, "quote": None})}
    )
    replies = {**answers(), "article_second_read": [harmless_second]}
    run = Run(model=FakeModelClient(replies))

    await run.start()

    assert [draft.disposition for draft in await run.journal.posted_drafts()] == [Disposition.CLOSE]


async def test_run_escalates_when_second_article_read_changes_decision_to_escalate():
    from tests.unit.pipeline._cases import ARTICLE_OF

    accused_second = ARTICLE_OF["MED-00001"].model_copy(
        update={"subject_role": ARTICLE_OF["MED-00001"].subject_role.model_copy(update={"value": SubjectRole.ACCUSED})}
    )
    replies = {**answers(), "article_second_read": [accused_second]}
    run = Run(model=FakeModelClient(replies))

    await run.start()

    assert [draft.disposition for draft in await run.journal.posted_drafts()] == [Disposition.ESCALATE]


async def test_run_escalates_when_second_article_read_fails():
    replies = {**answers(), "article_second_read": [ModelUnavailable("down")]}
    run = Run(model=FakeModelClient(replies))

    await run.start()

    assert [draft.disposition for draft in await run.journal.posted_drafts()] == [Disposition.ESCALATE]


@pytest.mark.parametrize(
    ("threshold", "result"), [(0.9, "confirmed_match"), (1.0, "possible_match_discounted")], ids=["near", "exact-only"]
)
async def test_run_screens_with_the_name_threshold_of_the_rulings(threshold, result):
    chosen = rulings("screening", "company_name_agrees", threshold)
    run = Run(FakeBankGateway(world(listed="PAYEEHOUSES Ltd")), rulings=chosen)

    await run.start()

    assert [draft.screening_result for draft in await run.journal.posted_drafts()] == [result]


def _mixed_roles(associate):
    # Use real ownership and screening. The article supplies age but no city or nationality.
    case = Case()
    for policy in live_policies():
        case.world.policy(policy.policy_id, policy.text.text)
    case.world.person("Mira Holt", entity_id="P", date_of_birth="1982-05-16")
    case.world.company("Valley Ltd", entity_id="A", directors=["P"])
    case.world.company("Harbor Ltd", entity_id="B", owners=[("P", 100)])
    case.account("A", "NMB-A")
    case.account("B", "EXT-B")
    case.pay("TX-1", "NMB-C", "NMB-A")
    case.pay("TX-2", "NMB-A", "EXT-B", offset=1)
    article, reading = story(city=None, associate=associate)
    case.world.article(article.headline.text, article.text.text, published=article.published)
    model = FakeModelClient({"article_facts": [reading], "article_second_read": [reading]})
    return Run(case.gateway(), model=model)


@pytest.mark.parametrize(
    ("associate", "expected"),
    [
        pytest.param("Harbor Ltd", "discounted", id="owns-only"),
        pytest.param("Valley Ltd", "relevant", id="directs"),
    ],
)
async def test_run_person_article_counts_only_the_company_the_person_directs(associate, expected):
    run = _mixed_roles(associate)

    await run.start()

    facts, _ = run.writer.given[0]
    assert facts.screening.media_outcome == expected


async def test_run_notes_where_each_document_came_from():
    run = Run()

    await run.start()

    facts, _ = run.writer.given[0]
    assert [document.source.record_id for document in facts.documents.documents] == ["DOC-000001"]


async def test_run_with_an_unreadable_payment_reads_no_document():
    bank = FakeBankGateway(world())
    bank.fail_next("get_transaction", ServiceUnavailable("down"), times=5)
    run = Run(bank)

    await run.start()

    assert run.asked("get_document") == []


async def test_run_with_an_unreadable_payment_still_compares_the_funnel():
    bank = FakeBankGateway(world())
    bank.fail_next("get_transaction", ServiceUnavailable("down"), times=5)
    run = Run(bank)

    await run.start()

    assert "funnel_activity" in [call.prompt.prompt_id for call in run.model.calls]


# ---------- a review date with no procedure ----------
async def test_run_before_2025_records_an_exception():
    run = Run(FakeBankGateway(world(review_date="2024-06-01")))

    await run.start()

    assert [(alert_id, kind) for alert_id, kind, _ in run.journal.exceptions] == [(ALERT, "review_date_out_of_range")]


async def test_run_before_2025_posts_nothing():
    run = Run(FakeBankGateway(world(review_date="2024-06-01")))

    await run.start()

    assert run.asked("post_review") == []


# ---------- a restart (R-01) ----------
@pytest.mark.parametrize("step", list(STAGES), ids=str)
async def test_run_stopped_after_any_step_gives_the_same_draft_as_one_never_stopped(step):
    whole = Run()
    await whole.start()
    stopped = await _stop_after(step)

    await Run(stopped.bank, journal=stopped.journal).start()

    assert await stopped.journal.posted_drafts() == await whole.journal.posted_drafts()


@pytest.mark.parametrize("step", list(STAGES), ids=str)
async def test_run_stopped_after_any_step_never_runs_a_finished_step_again(step):
    stopped = await _stop_after(step)

    await Run(stopped.bank, journal=stopped.journal).start()

    assert len(stopped.journal.saved) == len(STAGES)


async def test_run_after_a_restart_searches_no_name_again():
    stopped = await _stop_after(Step.SCREENING)

    await Run(stopped.bank, journal=stopped.journal).start()

    assert len(stopped.asked("search_screening")) == 1


async def test_run_after_a_restart_can_still_read_the_alerts_documents():
    stopped = await _stop_after(Step.FLOW)
    new_session = FakeBankGateway(world())

    assert await Run(new_session, journal=stopped.journal).start() is Outcome.POSTED


async def test_run_after_a_restart_continues_with_the_same_graph():
    whole = Run()
    await whole.start()
    stopped = await _stop_after(Step.FLOW)

    await Run(stopped.bank, journal=stopped.journal).start()

    saved = [await run.journal.load_progress(ALERT) for run in (stopped, whole)]
    assert saved[0].graph_snapshot == saved[1].graph_snapshot


async def test_run_when_one_of_two_steps_side_by_side_fails_keeps_the_other():
    run = Run(StopsInScreening(world()))

    with pytest.raises(Stopped):
        await run.start()

    assert Step.FUNNEL_ACTIVITY in (await run.journal.load_progress(ALERT)).findings


async def test_run_when_ownership_fails_sends_no_document_to_a_model():
    """Without the names Ownership finds, nothing could be hidden."""
    run = Run(StopsInOwnership(world()))

    with pytest.raises(Stopped):
        await run.start()

    assert run.model.calls == []


# ---------- an alert that changed between two runs (G-05) ----------
async def _restart_with(changed, step=Step.EDITIONS):
    """Stop a run after `step`, change the bank's alert, and start again."""
    stopped = Run(FakeBankGateway(world(review_date="2026-06-30")), journal=StoppingJournal(step))
    with pytest.raises(Stopped):
        await stopped.start()
    again = Run(FakeBankGateway(changed), journal=stopped.journal)
    return again, await again.start()


def _another_document():
    data = world(review_date="2026-06-30")
    data["documents"]["DOC-NEW"] = "A new letter from the customer."
    data["alerts"][0]["documents"].append("DOC-NEW")
    return data


CHANGES = [
    pytest.param(lambda: world(review_date="2026-07-01"), id="review-date"),
    pytest.param(_another_document, id="document-added"),
]


@pytest.mark.parametrize("changed", CHANGES)
async def test_restart_of_an_alert_that_changed_holds_it_for_the_operator(changed):
    run, _ = await _restart_with(changed())

    assert run.journal.held == {ALERT: "alert_changed"}


@pytest.mark.parametrize("changed", CHANGES)
async def test_restart_of_an_alert_that_changed_posts_nothing(changed):
    run, _ = await _restart_with(changed())

    assert run.asked("post_review") == []


async def test_restart_of_an_alert_that_changed_after_its_draft_was_written_posts_nothing():
    run, _ = await _restart_with(world(review_date="2026-07-01"), Step.DRAFT)

    assert run.asked("post_review") == []


async def test_restart_of_an_alert_that_is_the_same_goes_on():
    _, outcome = await _restart_with(world(review_date="2026-06-30"))

    assert outcome is Outcome.POSTED


# ---------- the reviewer ----------
async def test_run_sends_the_writer_what_the_reviewer_refused():
    run = Run(reviewer=StandInReviewer(REFUSED))

    await run.start()

    assert [failures for _, failures in run.writer.given] == [(), REFUSED.failures]


@pytest.mark.parametrize(
    ("refusals", "narrative"),
    [(1, "Draft 2 about CUST"), (2, "Draft 3 about CUST"), (3, "Written by code")],
    ids=["one-repair", "two-repairs", "repairs-used-up"],
)
async def test_run_posts_the_first_draft_that_passes_the_review(refusals, narrative):
    run = Run(reviewer=StandInReviewer(*[REFUSED] * refusals))

    await run.start()

    assert [draft.narrative for draft in await run.journal.posted_drafts()] == [narrative]


async def test_run_with_no_draft_that_passes_posts_nothing():
    run = Run(reviewer=StandInReviewer(*[REFUSED] * 4))

    with pytest.raises(GuardrailViolation):
        await run.start()

    assert run.asked("post_review") == []


# ---------- two alerts at once (R-08) ----------
@pytest.mark.parametrize("stop_after", [None, *STAGES], ids=str)
async def test_run_of_two_alerts_at_once_shares_nothing_between_them(stop_after):
    bank = FakeBankGateway(world(second_alert=True))
    journal = StoppingJournal(stop_after, OTHER)
    first = Run(bank, journal=journal, model=FakeModelClient(answers(count=4)))
    await asyncio.gather(first.start(ALERT), first.start(OTHER), return_exceptions=True)

    again = Run(bank, journal=journal, model=FakeModelClient(answers(count=4)))
    await again.start(OTHER)

    markers = {"MCUST", "MARKERCORP", "NMB-MC", "MED-00002", "DOC-000002", OTHER}
    saved = str(await journal.load_progress(ALERT))
    assert [marker for marker in markers if f"'{marker}'" in saved] == []


# ---------- the journal on disk (slow) ----------
@pytest.mark.slow
async def test_real_journal_gives_the_same_draft_after_it_is_closed_and_opened(tmp_path):
    whole = Run()
    await whole.start()
    bank = FakeBankGateway(world())
    async with open_journal(tmp_path / "journal.sqlite", clock=FakeClock()) as journal:
        with pytest.raises(Stopped):
            await Run(StopsInOwnership(world()), journal=journal).start()

    async with open_journal(tmp_path / "journal.sqlite", clock=FakeClock()) as journal:
        await Run(bank, journal=journal).start()
        drafts = await journal.posted_drafts()

    assert drafts == await whole.journal.posted_drafts()


# ---------- Recovery and second-read boundaries ----------
def _run_with_sources(*, documents, articles):
    data = world()
    if not documents:
        data["alerts"][0]["documents"] = []
    if not articles:
        data["media"] = {}
    return Run(bank=FakeBankGateway(data))


@pytest.mark.parametrize(
    ("documents", "articles", "expected"),
    [
        pytest.param(True, False, ["document_second_read"], id="document-only"),
        pytest.param(False, True, ["article_second_read"], id="article-only"),
        pytest.param(False, False, [], id="no-decisive-sources"),
    ],
)
async def test_close_rechecks_only_the_available_decisive_sources(documents, articles, expected):
    run = _run_with_sources(documents=documents, articles=articles)

    await run.start()

    calls = [call.prompt.prompt_id for call in run.model.calls]
    assert [name for name in calls if name.endswith("second_read")] == expected


async def _resume_with_edition_changes(**changes):
    journal = StoppingJournal(stop_after=Step.EDITIONS)
    with pytest.raises(Stopped):
        await Run(journal=journal).start()
    saved = await journal.load_progress(ALERT)
    editions = saved.findings[Step.EDITIONS]
    await journal.save_step(ALERT, Step.EDITIONS, {**editions, **changes}, saved.graph_snapshot)
    data = world()
    data["alerts"][0].update(changes.get("alert", {}))
    return Run(bank=FakeBankGateway(data), journal=journal)


async def test_restart_cannot_use_an_edition_without_its_saved_text():
    run = await _resume_with_edition_changes(texts=[])

    with pytest.raises(GuardrailViolation, match="no saved text"):
        await run.start()


async def test_restart_rejects_saved_procedures_for_an_out_of_scope_review():
    # Simulate an inconsistent restart where the saved policies belong to a later review year.
    alert = world(review_date="2024-12-31")["alerts"][0]
    run = await _resume_with_edition_changes(alert=alert)

    with pytest.raises(GuardrailViolation, match="Screening refused"):
        await run.start()


class _UnavailableReviewer:
    async def review(self, *args):
        from aml_agent.contracts import ModelUnavailable

        raise ModelUnavailable()


async def test_unavailable_reviewer_cannot_bypass_code_checks_on_a_draft_without_citations():
    # Run's stand-in writer and code note omit citations, which must fail the independent code check.
    run = Run(reviewer=_UnavailableReviewer())

    with pytest.raises(GuardrailViolation, match="code note"):
        await run.start()


async def test_give_up_records_the_failure_of_an_incomplete_code_note():
    run = Run()

    await run.pipeline.give_up(alert_row(ALERT), "alert_failed")

    assert (ALERT, "bare_draft", "GuardrailViolation") in run.journal.exceptions


async def test_repeated_factual_failures_stop_after_two_writer_repairs_and_one_code_note():
    run = Run(reviewer=StandInReviewer(REFUSED, REFUSED, REFUSED, REFUSED))

    with pytest.raises(GuardrailViolation, match="no draft"):
        await run.start()

    assert [e.input_source for e in run.trace.entries(ALERT) if e.agent == REVIEWER] == [
        WRITER_NOTE,
        WRITER_NOTE,
        WRITER_NOTE,
        CODE_NOTE,
    ]
