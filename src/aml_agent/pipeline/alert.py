"""One alert, step by step (plan §3.2, docs/architecture.md section 5).

Each finished step is saved with the graph as it then stands. A run starts from what is saved: a saved step is read
back and never run again. Nothing is kept here between alerts.
"""

import asyncio
import datetime as dt
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, JsonValue

from aml_agent.agents import documents, flow, ownership, screening_media
from aml_agent.agents.articles import ArticleReader, reevaluate_articles
from aml_agent.agents.citations import repair_citations
from aml_agent.agents.policy_review import CaseSources
from aml_agent.agents.reviewer import code_review, prepare_draft
from aml_agent.contracts import (
    AlertDetail,
    AlertQueue,
    AlertSummary,
    Article,
    ArticleReading,
    CallContext,
    CaseFacts,
    Decision,
    Disposition,
    DocFacts,
    Document,
    DocumentFindings,
    Draft,
    FlowFindings,
    GuardrailViolation,
    ModelInvalidOutput,
    ModelRefused,
    ModelTruncated,
    ModelUnavailable,
    OwnershipFindings,
    Policy,
    PolicyFamily,
    PolicyReview,
    ReviewCheck,
    ReviewFailure,
    ReviewResult,
    ScreeningFindings,
    SecondRead,
    Step,
    TraceEntry,
    UntrustedText,
)
from aml_agent.graph import CaseGraph
from aml_agent.guardrails.draft_text import conduct_failures
from aml_agent.guardrails.policy_evidence import NOT_REVIEWED
from aml_agent.observability.summary import CODE_NOTE, REVIEWER, STEP_SAVED, WRITER_NOTE
from aml_agent.pipeline.masking import case_table, masking_with
from aml_agent.pipeline.parts import Parts
from aml_agent.pipeline.posting import Outcome, post_once
from aml_agent.pipeline.saved import SavedDocuments, SavedEditions, SavedScreening, SecondReads
from aml_agent.pipeline.tracing import tracing_step
from aml_agent.pipeline.unfinished import Refused, bare_draft, unfinished_case, with_neutral_claims, without_refused
from aml_agent.policy import (
    Parameters,
    Rulings,
    SettingsTable,
    check_editions,
    decide,
    edition_of,
    parameters_in_force,
    recount,
    with_unseen_parties,
)
from aml_agent.policy.company_suffixes import load_company_suffixes
from aml_agent.policy.editions import policies_in_force
from aml_agent.policy.settings_table import Alert2026Parameters, Screen2026Parameters
from aml_agent.ports import BankGateway, Clock, Journal, ModelClient, TraceSink
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.resilience.screening import ScreeningSession

COMPONENT = "pipeline"
REPAIRS = 2
"""How often the writer may correct a draft the reviewer refused (plan §8)."""


@dataclass
class _Case:
    alert: AlertDetail
    ctx: CallContext
    graph: CaseGraph
    saved: Mapping[Step, JsonValue]
    checkpoint: asyncio.Lock = field(default_factory=asyncio.Lock)


async def _both[A, B](first: Coroutine[Any, Any, A], second: Coroutine[Any, Any, B]) -> tuple[A, B]:
    """Run two steps side by side. If one fails, the other still finishes and is saved."""
    one, two = await asyncio.gather(first, second, return_exceptions=True)
    if isinstance(one, BaseException):
        raise one
    if isinstance(two, BaseException):
        raise two
    return one, two


class AlertPipeline:
    """One per run, shared by its workers. `bank` and `model` are the traced clients that the parts also use."""

    def __init__(
        self,
        *,
        bank: BankGateway,
        model: ModelClient,
        journal: Journal,
        trace: TraceSink,
        clock: Clock,
        prompts: PromptRegistry,
        settings_table: SettingsTable,
        rulings: Rulings,
        parts: Parts | None = None,
        queue: Callable[[], AlertQueue | None] | None = None,
    ) -> None:
        self._bank, self._model, self._journal, self._trace, self._clock = bank, model, journal, trace, clock
        self._prompts, self._table, self._rulings = prompts, settings_table, rulings
        self._suffixes = load_company_suffixes()
        self._refused: dict[str, Refused] = {}
        self._parts = parts or Parts.from_agents(model, prompts)
        self._queue = queue
        # Shared, so that searches for one name run one at a time across alerts. Attempts are counted per alert (OP-17).
        self._screening = ScreeningSession(bank, journal, clock)

    def _current_queue(self) -> AlertQueue | None:
        return self._queue() if self._queue is not None else None

    async def run(self, alert_id: str) -> Outcome:
        """Take an unfinished alert from its last saved step to a confirmed receipt."""
        if any(draft.alert_id == alert_id for draft in await self._journal.posted_drafts()):
            # The run stopped after it began to post. The review may be queued, and the service can't tell us.
            await self._journal.hold_for_operator(alert_id, "post_unconfirmed")
            return Outcome.HELD
        case = await self._open(alert_id)
        editions = await self._step(case, Step.EDITIONS, SavedEditions, lambda: self._editions(case))
        if editions.alert != case.alert:
            # The saved findings are about the alert as it was. They can't be mixed with what it says now.
            await self._journal.hold_for_operator(alert_id, "alert_changed")
            return Outcome.HELD
        parameters = parameters_in_force(editions.result, self._table, self._rulings)
        if parameters is None:
            await self._journal.record_exception(alert_id, "review_date_out_of_range", "No procedure is in force")
            return Outcome.STOPPED
        draft = await self._investigate(case, editions, parameters)
        self._refused.pop(alert_id, None)
        with tracing_step("post"):
            return await post_once(case.ctx, draft, bank=self._bank, journal=self._journal)

    async def give_up(self, row: AlertSummary, why: str) -> Outcome:
        """End an alert that can't be finished with what was found (OP-36).

        `why` is `alert_failed` or `deadline_reached`. No model is called. The bank is asked only for the alert and the
        policies, and only when they were never saved.
        """
        alert_id = row.alert_id
        ctx = CallContext(alert_id=alert_id, component=COMPONENT)
        if any(draft.alert_id == alert_id for draft in await self._journal.posted_drafts()):
            await self._journal.hold_for_operator(alert_id, "post_unconfirmed")
            return Outcome.HELD
        draft: Draft | None
        try:
            draft = await self._unfinished_draft(alert_id, why)
        except Exception as error:
            # The alert or its saved findings can't be used. It still needs its entry, so nothing may stop it here.
            await self._journal.record_exception(alert_id, "bare_draft", type(error).__name__)
            draft = bare_draft(row, why)
        if draft is None:
            await self._journal.record_exception(alert_id, "review_date_out_of_range", "No procedure is in force")
            return Outcome.STOPPED
        self._refused.pop(alert_id, None)
        with tracing_step("post"):
            return await post_once(ctx, draft, bank=self._bank, journal=self._journal)

    async def _unfinished_draft(self, alert_id: str, why: str) -> Draft | None:
        """The draft code writes from the saved steps, or None when no procedure is in force."""
        progress = await self._journal.load_progress(alert_id)
        saved = progress.findings
        if Step.DRAFT in saved:
            return Draft.model_validate(saved[Step.DRAFT])
        if Step.EDITIONS in saved:
            alert = SavedEditions.model_validate(saved[Step.EDITIONS]).alert
            graph = CaseGraph.restore(alert_id, progress.graph_snapshot)
            case = _Case(alert, CallContext(alert_id=alert_id, component=COMPONENT), graph, saved)
        else:
            case = await self._open(alert_id)
        with tracing_step(Step.EDITIONS):
            editions = await self._step(case, Step.EDITIONS, SavedEditions, lambda: self._editions(case))
        parameters = parameters_in_force(editions.result, self._table, self._rulings)
        if parameters is None:
            return None
        facts, sources = unfinished_case(
            editions, saved, case.graph.kyc(case.alert.customer_id), why, queue=self._current_queue()
        )
        decision = decide(facts, parameters)
        reviewed = saved.get(Step.POLICY_REVIEW)
        review = NOT_REVIEWED if reviewed is None else PolicyReview.model_validate(reviewed)
        draft = with_neutral_claims(
            prepare_draft(self._parts.code_note(facts, decision, review, sources), facts, sources)
        )
        started_at, start = self._clock.now(), self._clock.monotonic()
        result = code_review(draft, facts, sources, parameters)
        self._trace_review(facts, CODE_NOTE, result, started_at, start)
        if not result.passed:
            raise GuardrailViolation(f"the unfinished draft for {alert_id} did not pass the review")
        return without_refused(draft, self._refused.get(alert_id, Refused()))

    async def _open(self, alert_id: str) -> _Case:
        progress = await self._journal.load_progress(alert_id)
        ctx = CallContext(alert_id=alert_id, component=COMPONENT)
        # Read on every start, also a restart: the gateway serves only documents on a manifest it has read.
        with tracing_step("alert"):
            alert = await self._bank.get_alert(ctx, alert_id)
        started = progress.last_step is not None
        graph = CaseGraph.restore(alert_id, progress.graph_snapshot) if started else CaseGraph(alert_id)
        return _Case(alert, ctx, graph, progress.findings)

    async def _step[T: BaseModel](self, case: _Case, step: Step, shape: type[T], work: Callable[[], Awaitable[T]]) -> T:
        """The saved findings of a step, or run it and save it. Both ways the caller gets what the journal holds."""
        if step in case.saved:
            return shape.model_validate(case.saved[step])
        started_at, start = self._clock.now(), self._clock.monotonic()
        with tracing_step(step):
            findings = (await work()).model_dump(mode="json")
        # Screening and the funnel run concurrently. Only serialize their checkpoints.
        async with case.checkpoint:
            try:
                await self._journal.save_step(case.alert.alert_id, step, findings, case.graph.snapshot())
            except (Exception, asyncio.CancelledError):
                if step is Step.SCREENING:
                    # The funnel may still save. Use the last committed graph, even if the
                    # interruption happened just after the screening transaction committed.
                    progress = await self._journal.load_progress(case.alert.alert_id)
                    case.graph = CaseGraph.restore(case.alert.alert_id, progress.graph_snapshot)
                raise
        self._trace.write(
            TraceEntry(
                alert_id=case.alert.alert_id,
                step=step,
                agent=COMPONENT,
                input_source=STEP_SAVED,
                output=findings,
                started_at=started_at,
                duration_ms=round((self._clock.monotonic() - start) * 1000),
                retries=0,
            )
        )
        return shape.model_validate(findings)

    # ---------- the steps ----------
    async def _investigate(self, case: _Case, editions: SavedEditions, parameters: Parameters) -> Draft:
        """Steps 3 to 8, in the order of plan §3.2."""
        found = await self._step(case, Step.FLOW, FlowFindings, lambda: self._flow(case, parameters))
        # Ownership comes first: the names it finds are hidden from every model call after it.
        owners = await self._step(
            case, Step.OWNERSHIP, OwnershipFindings, lambda: self._ownership(case, parameters, found)
        )
        with self._masked(case, found):
            documents_step = await self._step(
                case, Step.DOCUMENTS, SavedDocuments, lambda: self._documents(case, editions, found)
            )
        screening_step, read = await _both(
            self._step(
                case,
                Step.SCREENING,
                SavedScreening,
                lambda: self._screen(case, editions, parameters, owners),
            ),
            self._funnel_activity(case, editions, parameters, found, owners, documents_step.findings),
        )
        # Keep full texts out of CaseFacts. A restart or a second read must use the original citation sources.
        sources = CaseSources(
            policies=tuple(Policy(policy_id=text.source_id, text=text) for text in editions.texts),
            documents=documents_step.originals,
            articles=screening_step.originals,
            kyc=case.graph.kyc(case.alert.customer_id),
            queue=self._current_queue(),
        )
        facts = with_unseen_parties(
            CaseFacts(
                alert=case.alert,
                editions=editions.result,
                flow=found,
                ownership=owners,
                screening=screening_step.findings,
                documents=read,
            )
        )
        decision = await self._step(case, Step.DECISION, Decision, lambda: _done(decide(facts, parameters)))
        with self._masked(case, found, read):
            review = await self._step(
                case, Step.POLICY_REVIEW, PolicyReview, lambda: self._policy_review(facts, decision, sources)
            )
            if decision.disposition is Disposition.CLOSE:
                facts = await self._read_again(
                    case, editions, facts, decision, parameters, self._article_reader(editions)
                )
                # Reads that disagree on the closure outcome are a failed check (OP-29).
                decision = decide(facts, parameters)
            return await self._step(
                case, Step.DRAFT, Draft, lambda: self._draft(facts, decision, review, sources, parameters)
            )

    def _masked(
        self, case: _Case, found: FlowFindings, read: DocumentFindings | None = None
    ) -> AbstractContextManager[None]:
        """Hide the bank's names and accounts from every model call made inside. Needs Ownership to have finished."""
        table = case_table(
            case.alert,
            found,
            case.graph.entity_records(),
            self._suffixes,
            kyc=case.graph.kyc(case.alert.customer_id),
            documents=read,
        )
        return masking_with(table)

    async def _policy_review(self, facts: CaseFacts, decision: Decision, sources: CaseSources) -> PolicyReview:
        """The review changes no verdict, so the decision stands without it (OP-42)."""
        try:
            return await self._parts.policy_review(facts, decision, sources)
        except (ModelUnavailable, ModelInvalidOutput, ModelRefused, ModelTruncated):
            return NOT_REVIEWED

    async def _editions(self, case: _Case) -> SavedEditions:
        listed = (await self._bank.list_policies(case.ctx)).policies
        policies = [await self._bank.get_policy(case.ctx, item.policy_id) for item in listed]
        screening_policy = self._rulings.screening.in_scope_policy.value
        result = check_editions(
            case.alert.review_date, case.alert.rule_id, policies, self._table, screening_policy=screening_policy
        )
        active = (
            policies_in_force(policies, case.alert.review_date, screening_policy=screening_policy)
            if edition_of(result, PolicyFamily.ALERT)
            else {}
        )
        texts = tuple(policy.text for policy in policies if policy.policy_id in active)
        return SavedEditions(alert=case.alert, result=result, texts=texts)

    async def _flow(self, case: _Case, parameters: Parameters) -> FlowFindings:
        numbers = flow.FlowParameters.of(parameters)
        return await flow.run(case.alert, numbers, case.graph, bank=self._bank, clock=self._clock)

    async def _ownership(self, case: _Case, parameters: Parameters, found: FlowFindings) -> OwnershipFindings:
        numbers = ownership.OwnershipParameters.of(parameters)
        return await ownership.run(case.alert, found, numbers, case.graph, bank=self._bank, clock=self._clock)

    async def _documents(self, case: _Case, editions: SavedEditions, found: FlowFindings) -> SavedDocuments:
        originals: list[Document] = []
        if found.credited_account is None or found.payment_date is None:
            # With no payment to compare them with, the documents can support nothing.
            unread = tuple(DocFacts(doc_id=doc_id, reading=None) for doc_id in case.alert.documents)
            read = DocumentFindings(documents=unread, account_found_in=(), activity_judgment=None, disagreements=())
        else:
            read = await self._read_documents(case, editions, found, on_document=originals.append)
        return SavedDocuments(findings=read, originals=tuple(originals))

    async def _read_documents(
        self, case: _Case, editions: SavedEditions, found: FlowFindings, **later: Any
    ) -> DocumentFindings:
        # Only the funnel comparison gets here with no payment, and it reads no document.
        return await documents.run(
            case.alert,
            bank=self._bank,
            model=self._model,
            prompts=self._prompts,
            credited_account=found.credited_account or "",
            payment_date=found.payment_date or case.alert.alert_date,
            policy_reference=_text(editions, PolicyFamily.ALERT),
            clock=self._clock,
            **later,
        )

    async def _screen(
        self,
        case: _Case,
        editions: SavedEditions,
        parameters: Parameters,
        owners: OwnershipFindings,
    ) -> SavedScreening:
        originals: list[Article] = []
        procedure = edition_of(editions.result, PolicyFamily.SCREENING)
        assert procedure is not None  # parameters_in_force found one
        registry = case.graph.entity_records()
        media_min_identifiers = (
            parameters.screening.media_min_identifiers if isinstance(parameters.screening, Screen2026Parameters) else 2
        )
        findings = await screening_media.run(
            owners.party_requests,
            alert_id=case.alert.alert_id,
            session=self._screening,
            review_date=case.alert.review_date,
            registry=registry,
            directors_by_company={
                key: links.directors for key in registry if (links := case.graph.relationships(key)) is not None
            },
            parameters=screening_media.ScreeningParameters(
                procedure.policy_id, parameters.screening.max_attempts, media_min_identifiers
            ),
            rulings=self._rulings.screening,
            media_rulings=self._rulings.media,
            owners_by_entity=owners.owners_by_entity,
            reader=self._article_reader(editions, originals.append),
            graph=case.graph,
        )
        if findings is None:
            raise GuardrailViolation("Screening refused a review date that has procedures in force")
        return SavedScreening(findings=findings, originals=tuple(originals))

    async def _funnel_activity(
        self,
        case: _Case,
        editions: SavedEditions,
        parameters: Parameters,
        found: FlowFindings,
        owners: OwnershipFindings,
        read: DocumentFindings,
    ) -> DocumentFindings:
        """Step 5b: one comparison, only when the counts and the outflow hold without the senders that don't count."""
        if not isinstance(parameters.alert, Alert2026Parameters) or found.funnel is None:
            return read
        result = recount(found.funnel, owners.funnel_senders, parameters.alert, self._rulings)
        if result.span is None or not result.met:
            return read
        comparison = documents.FunnelComparison(
            credit_count=result.span.credits,
            sender_count=result.span.senders,
            counts_met=result.span.counts_met,
            outflow_met=result.span.outflow_met,
            expected_activity=owners.expected_activity,
        )
        with self._masked(case, found, read):
            return await self._step(
                case,
                Step.FUNNEL_ACTIVITY,
                DocumentFindings,
                lambda: self._read_documents(case, editions, found, previous=read, comparison=comparison),
            )

    async def _read_again(
        self,
        case: _Case,
        editions: SavedEditions,
        facts: CaseFacts,
        decision: Decision,
        parameters: Parameters,
        reader: ArticleReader,
    ) -> CaseFacts:
        """Step 7: before a closure, a second read of every document and article the decision must cite."""
        doc_ids = tuple(item for item in decision.required_citations if item in facts.alert.documents)
        known = {article.article_id for article in facts.screening.articles}
        article_ids = tuple(item for item in decision.required_citations if item in known)

        async def work() -> SecondReads:
            read, screening = facts.documents, facts.screening
            second_docs: dict[str, DocFacts] = {}
            second_articles: dict[str, tuple[Article | None, ArticleReading | None]] = {}
            if doc_ids:
                read = await self._read_documents(
                    case,
                    editions,
                    facts.flow,
                    previous=facts.documents,
                    second_read_ids=doc_ids,
                    on_second_read=lambda doc: second_docs.__setitem__(doc.doc_id, doc),
                )
            if article_ids:
                again = await screening_media.run(
                    (),
                    alert_id=case.alert.alert_id,
                    session=self._screening,
                    review_date=case.alert.review_date,
                    registry={},
                    reader=reader,
                    previous=facts.screening,
                    second_read_ids=article_ids,
                    on_second_read=lambda aid, art, rdg: second_articles.__setitem__(aid, (art, rdg)),
                )
                screening = again if again is not None else screening
            read, screening = self._filter_close_agreeing_disagreements(
                case, facts, read, screening, second_docs, second_articles, parameters
            )
            differ = {item.source_id: item.fields for item in (*read.disagreements, *screening.disagreements)}
            reads = tuple(
                SecondRead(source_id=item, agrees=item not in differ, fields=differ.get(item, ()))
                for item in (*doc_ids, *article_ids)
            )
            return SecondReads(documents=read, screening=screening, reads=reads)

        second = await self._step(case, Step.SECOND_READS, SecondReads, work)
        return facts.model_copy(
            update={"documents": second.documents, "screening": second.screening, "second_reads": second.reads}
        )

    def _filter_close_agreeing_disagreements(
        self,
        case: _Case,
        facts: CaseFacts,
        read: DocumentFindings,
        screening: ScreeningFindings,
        second_docs: Mapping[str, DocFacts],
        second_articles: Mapping[str, tuple[Article | None, ArticleReading | None]],
        parameters: Parameters,
    ) -> tuple[DocumentFindings, ScreeningFindings]:
        """Keep a second-read disagreement only if the second read failed or changes the decision away from close."""
        if not read.disagreements and not screening.disagreements:
            return read, screening

        clean_base = facts.model_copy(
            update={
                "documents": read.model_copy(update={"disagreements": ()}),
                "screening": screening.model_copy(update={"disagreements": ()}),
                "second_reads": (),
            }
        )
        registry = case.graph.entity_records()
        directors_by_company = {
            key: links.directors for key in registry if (links := case.graph.relationships(key)) is not None
        }
        media_min_identifiers = (
            parameters.screening.media_min_identifiers if isinstance(parameters.screening, Screen2026Parameters) else 2
        )

        def closes_cleanly(candidate: CaseFacts) -> bool:
            verdict = decide(candidate, parameters)
            return verdict.disposition is Disposition.CLOSE and not verdict.reasons and not verdict.failed_checks

        def with_docs(base: CaseFacts, ids: Sequence[str]) -> CaseFacts | None:
            replacements: dict[str, DocFacts] = {}
            for doc_id in ids:
                doc = second_docs.get(doc_id)
                if doc is None or doc.reading is None:
                    return None
                replacements[doc_id] = doc
            updated = tuple(replacements.get(doc.doc_id, doc) for doc in base.documents.documents)
            return base.model_copy(update={"documents": base.documents.model_copy(update={"documents": updated})})

        def with_articles(base: CaseFacts, ids: Sequence[str]) -> CaseFacts | None:
            overrides: dict[str, tuple[Article, ArticleReading]] = {}
            for article_id in ids:
                pair = second_articles.get(article_id)
                if pair is None or pair[0] is None or pair[1] is None:
                    return None
                overrides[article_id] = (pair[0], pair[1])
            updated = reevaluate_articles(
                base.screening,
                overrides,
                base.ownership.party_requests,
                registry,
                rulings=self._rulings.screening,
                directors_by_company=directors_by_company,
                min_identifiers=media_min_identifiers,
                age_tolerance=self._rulings.media.age_tolerance.value,
            )
            return None if updated is None else base.model_copy(update={"screening": updated})

        doc_diff_ids = tuple(item.source_id for item in read.disagreements)
        art_diff_ids = tuple(item.source_id for item in screening.disagreements)
        combined = with_docs(clean_base, doc_diff_ids) if doc_diff_ids else clean_base
        if combined is not None and art_diff_ids:
            combined = with_articles(combined, art_diff_ids)
        combined_closes = combined is not None and closes_cleanly(combined)

        kept_docs = tuple(
            item
            for item in read.disagreements
            if not (
                combined_closes
                and (candidate := with_docs(clean_base, (item.source_id,))) is not None
                and closes_cleanly(candidate)
            )
        )
        kept_articles = tuple(
            item
            for item in screening.disagreements
            if not (
                combined_closes
                and (candidate := with_articles(clean_base, (item.source_id,))) is not None
                and closes_cleanly(candidate)
            )
        )
        return (
            read.model_copy(update={"disagreements": kept_docs}),
            screening.model_copy(update={"disagreements": kept_articles}),
        )

    async def _draft(
        self, facts: CaseFacts, decision: Decision, review: PolicyReview, sources: CaseSources, parameters: Parameters
    ) -> Draft:
        """Step 8. Even a code-built note must pass the checks on the saved evidence."""

        fallback = prepare_draft(self._parts.code_note(facts, decision, review, sources), facts, sources)
        reviewer = self._parts.start_review()

        async def review_of(draft: Draft, note: str) -> ReviewResult:
            started_at, start = self._clock.now(), self._clock.monotonic()
            result = await reviewer(draft, facts, sources, parameters, review)
            self._trace_review(facts, note, result, started_at, start)
            self._refused.setdefault(draft.alert_id, Refused()).add(draft, result, code_note=note == CODE_NOTE)
            return result

        def checked_fallback() -> Draft:
            started_at, start = self._clock.now(), self._clock.monotonic()
            result = code_review(fallback, facts, sources, parameters)
            self._trace_review(facts, CODE_NOTE, result, started_at, start)
            if not result.passed:
                raise GuardrailViolation(f"code note for {facts.alert.alert_id} failed the review")
            return fallback

        failures: tuple[ReviewFailure, ...] = ()
        needs_verdict = False
        citation_repair = None
        use_code = False
        writer_calls = 0
        try:
            # At most one initial draft and REPAIRS rewrites. The code note is always terminal.
            while True:
                if use_code:
                    draft = fallback
                else:
                    writer_calls += 1
                    proposed = await self._parts.case_writer(facts, decision, review, sources, failures)
                    draft = prepare_draft(proposed, facts, sources)
                    if citation_repair and draft.citations == citation_repair[0]:
                        draft = draft.model_copy(update={"citations": citation_repair[1]})
                    # The writer itself can fall back during an outage.
                    use_code = draft == fallback
                note = CODE_NOTE if use_code else WRITER_NOTE
                result = await review_of(draft, note)
                if any(f.check == ReviewCheck.QUOTE_SUPPORT for f in result.failures):
                    needs_verdict = True
                    revised = repair_citations(draft.citations, result.failures)
                    if citation_repair or revised == draft.citations:
                        break
                    citation_repair = (draft.citations, revised)
                    draft = draft.model_copy(update={"citations": revised})
                    result = await review_of(draft, note)
                    if any(f.check == ReviewCheck.QUOTE_SUPPORT for f in result.failures):
                        break
                    # The narrative judge runs only after citation support passes. Keep that
                    # correction even if the writer still has to remove a prohibited claim.
                    if fallback.citations == citation_repair[0] and all(
                        f.check in (ReviewCheck.NARRATIVE_SUPPORT, ReviewCheck.CONDUCT) for f in result.failures
                    ):
                        fallback = fallback.model_copy(update={"citations": revised})
                        needs_verdict = False
                if result.passed:
                    return draft
                failures = result.failures
                if use_code:
                    # Only wording objections are advisory on the independently checked code note.
                    if all(f.check == ReviewCheck.NARRATIVE_SUPPORT for f in failures):
                        return checked_fallback()
                    break
                prohibited = any(f.check == ReviewCheck.CONDUCT for f in failures)
                if prohibited:
                    needs_verdict = True
                if failures[0].check == ReviewCheck.FACTS:
                    prohibited = any(conduct_failures(draft, facts, sources.passages(facts)))
                use_code = writer_calls > REPAIRS or (writer_calls > 1 and prohibited)
        except (ModelUnavailable, ModelInvalidOutput, ModelRefused, ModelTruncated):
            if not needs_verdict:
                return checked_fallback()
        raise GuardrailViolation(f"no draft for {facts.alert.alert_id} passed the review")

    def _trace_review(
        self, facts: CaseFacts, note: str, result: ReviewResult, started_at: dt.datetime, start: float
    ) -> None:
        """Who wrote the note and what the reviewer said of it, for the operations page (plan §9.3)."""
        self._trace.write(
            TraceEntry(
                alert_id=facts.alert.alert_id,
                step=Step.DRAFT,
                agent=REVIEWER,
                input_source=note,
                output=result.model_dump(mode="json"),
                started_at=started_at,
                duration_ms=round((self._clock.monotonic() - start) * 1000),
                retries=0,
            )
        )

    def _article_reader(
        self, editions: SavedEditions, on_article: Callable[[Article], None] | None = None
    ) -> ArticleReader:
        policy = _text(editions, PolicyFamily.SCREENING)
        news = [part for part in policy.text.split("\n## ")[1:] if part.startswith("7.")]
        excerpt = UntrustedText(text=f"## {news[0].strip()}", source_id=policy.source_id) if news else policy
        return ArticleReader(self._model, self._prompts, excerpt, on_article=on_article, suffixes=self._suffixes)


async def _done[T](value: T) -> T:
    return value


def _text(editions: SavedEditions, family: PolicyFamily) -> UntrustedText:
    """The text of a family's procedure in force."""
    procedure = edition_of(editions.result, family)
    texts: Sequence[UntrustedText] = [
        text for text in editions.texts if procedure and text.source_id == procedure.policy_id
    ]
    if not texts:
        raise GuardrailViolation(f"the {family} procedure in force has no saved text")
    return texts[0]
