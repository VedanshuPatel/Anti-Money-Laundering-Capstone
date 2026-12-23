"""BP-10. Prepare a separate candidate, then review it without changing it (plan §8)."""

import dataclasses
from collections.abc import Iterator, Mapping

from pydantic import ValidationError

from aml_agent.agents.case_note import team
from aml_agent.agents.narrative_support import NarrativeJudge
from aml_agent.agents.policy_review import CaseSources
from aml_agent.agents.quote_support import QuoteJudge
from aml_agent.contracts import (
    CaseFacts,
    Citation,
    Decision,
    Disposition,
    Draft,
    PolicyReview,
    ReviewCheck,
    ReviewFailure,
    ReviewResult,
)
from aml_agent.guardrails.document_evidence import has_quote
from aml_agent.guardrails.draft_text import TextEvidence, conduct_failures
from aml_agent.guardrails.policy_evidence import check_review, restore_quote
from aml_agent.policy import Parameters, decide
from aml_agent.policy.authority import readable_documents


def _failure(check: ReviewCheck, field: str, detail: str) -> ReviewFailure:
    return ReviewFailure(check=check, field=field, detail=detail)


def _clean(text: str) -> str:
    return text.encode("utf-8", errors="ignore").decode("utf-8")


def _contract(draft: Draft) -> ReviewFailure | None:
    # A frozen Pydantic instance can still have been constructed or copied without validation.
    if not isinstance(draft, Draft) or set(vars(draft)) != set(Draft.model_fields):
        return _failure(ReviewCheck.CONTRACT, "draft", "Expected exactly the draft contract fields.")
    try:
        validated = Draft.model_validate(draft.model_dump(warnings=False))
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        field = ".".join(map(str, error["loc"])) or "draft"
        return _failure(ReviewCheck.CONTRACT, field, error["msg"])
    if validated != draft:
        return _failure(ReviewCheck.CONTRACT, "draft", "Use the contract types for all nested fields.")
    if not draft.narrative.strip():
        return _failure(ReviewCheck.CONTRACT, "narrative", "A non-empty note is required.")
    return None


def prepare_draft(draft: Draft, facts: CaseFacts, sources: CaseSources) -> Draft:
    """C-02/C-06. Corrections happen before review and never mutate the proposed draft."""
    if _contract(draft):
        return draft
    library = sources.passages(facts)
    citations = []
    for item in draft.citations:
        quote = _clean(item.quote)
        passages = library.get(item.source_id, ())
        if len(quote.strip()) >= 15 and not any(quote in text for text in passages):
            for text in passages:
                restored = restore_quote(quote, text)
                if restored and has_quote(restored, text):
                    quote = restored
                    break
        citations.append(item.model_copy(update={"quote": quote, "claim": _clean(item.claim)}))
    return draft.model_copy(
        update={
            "citations": tuple(citations),
            "follow_ups": tuple(q.model_copy(update={"question": _clean(q.question)}) for q in draft.follow_ups),
            "narrative": _clean(draft.narrative),
        }
    )


def _quotes(draft: Draft, facts: CaseFacts, library: Mapping[str, tuple[str, ...]]) -> Iterator[ReviewFailure]:
    check = ReviewCheck.QUOTES
    for i, item in enumerate(draft.citations):
        field = f"citations[{i}]"
        if item.source_id not in library:
            yield _failure(check, field + ".source_id", "Use a source retrieved for this alert.")
        elif not any(has_quote(item.quote, text) for text in library[item.source_id]):
            yield _failure(check, field + ".quote", "Use one exact passage of at least 15 characters from this source.")
        if not item.claim.strip():
            yield _failure(check, field + ".claim", "State what the passage establishes.")
    required = set(facts.editions.policy_ids)
    required.update(a.article_id for a in facts.screening.articles if a.reading)
    for doc in readable_documents(facts):
        if doc.doc_id not in library or len(library[doc.doc_id][0].strip()) >= 15:
            required.add(doc.doc_id)
    missing = required.difference(c.source_id for c in draft.citations)
    if missing:
        yield _failure(check, "citations", f"Missing evidence from {', '.join(sorted(missing))}.")


def _reasons(draft: Draft, facts: CaseFacts, expected: Decision) -> Iterator[ReviewFailure]:
    if len(draft.reasons) != len(set(draft.reasons)) or set(draft.reasons) != set(expected.reasons):
        yield _failure(ReviewCheck.REASONS, "reasons", "Match the reasons recomputed from the saved findings.")
    if draft.disposition != expected.disposition:
        yield _failure(ReviewCheck.REASONS, "disposition", "Use the engine's disposition.")
    if draft.disposition != Disposition.CLOSE:
        return
    # Step 7 rereads the deciding documents and articles. Policies are cited only.
    required = set(expected.required_citations).difference(expected.policy_ids)
    missing = required.difference(read.source_id for read in facts.second_reads)
    if missing:
        yield _failure(ReviewCheck.REASONS, "disposition", f"Missing second read for {', '.join(sorted(missing))}.")
    if (
        expected.failed_checks
        or any(f.code in {"media_search_incomplete", "article_unreadable"} for f in facts.screening.flags)
        or any(f.code == "kyc_unreadable" for f in facts.ownership.flags)
        or facts.documents.disagreements
        or facts.screening.disagreements
        or any(not r.agrees for r in facts.second_reads)
    ):
        yield _failure(ReviewCheck.REASONS, "disposition", "Closure requires completed checks and agreeing reads.")


def _questions(draft: Draft) -> Iterator[ReviewFailure]:
    for reason in draft.reasons:
        if not any(q.reason == reason for q in draft.follow_ups):
            yield _failure(ReviewCheck.FOLLOW_UPS, "follow_ups", f"Add a question for {reason}.")
    for i, item in enumerate(draft.follow_ups):
        if item.reason not in draft.reasons:
            yield _failure(ReviewCheck.FOLLOW_UPS, f"follow_ups[{i}].reason", "Use an applicable reason.")
        elif len(item.question.strip()) < 15 or team(item.reason).casefold() not in item.question.casefold():
            yield _failure(
                ReviewCheck.FOLLOW_UPS,
                f"follow_ups[{i}].question",
                f"Ask {team(item.reason)} a specific question of at least 15 characters.",
            )


def _facts(
    draft: Draft, facts: CaseFacts, expected: Decision, evidence: TextEvidence, *, code_only: bool
) -> Iterator[ReviewFailure]:
    for field, saved in (
        ("alert_id", facts.alert.alert_id),
        ("policy_ids", expected.policy_ids),
        ("flow_path", facts.flow.path),
        ("beneficial_owners", facts.ownership.beneficial_owners),
        ("screening_result", facts.screening.outcome),
        ("adverse_media", facts.screening.media_outcome),
    ):
        if getattr(draft, field) != saved:
            yield _failure(ReviewCheck.FACTS, field, "Use the value in the saved case.")
    yield from conduct_failures(draft, facts, evidence.library)
    yield from evidence.failures(draft, code_only=code_only)


def _verify(
    draft: Draft, facts: CaseFacts, sources: CaseSources, parameters: Parameters, *, code_only: bool = False
) -> Decision | ReviewResult:
    """Stop at the first failed stage or return the independently recomputed decision."""
    if error := _contract(draft):
        return ReviewResult(passed=False, failures=(error,))
    library = sources.passages(facts)
    failures = tuple(_quotes(draft, facts, library))
    if not failures:
        expected = decide(facts, parameters)
        failures = tuple(_reasons(draft, facts, expected)) or tuple(_questions(draft))
        if not failures:
            evidence = TextEvidence(facts, expected, library, sources.related_alert_ids(facts))
            failures = tuple(_facts(draft, facts, expected, evidence, code_only=code_only))
        if not failures:
            return expected
    return ReviewResult(passed=False, failures=failures)


def code_review(draft: Draft, facts: CaseFacts, sources: CaseSources, parameters: Parameters) -> ReviewResult:
    """The deterministic checks also apply during a model outage."""
    result = _verify(draft, facts, sources, parameters, code_only=True)
    return result if isinstance(result, ReviewResult) else ReviewResult(passed=True, failures=())


@dataclasses.dataclass(frozen=True)
class Reviewer:
    """One alert's draft and repairs. Never share verdicts between review sessions."""

    judge: QuoteJudge
    narrative: NarrativeJudge
    _supported: set[tuple[str, Citation]] = dataclasses.field(
        default_factory=set, init=False, repr=False, compare=False
    )

    async def _check_citations(self, draft: Draft) -> tuple[ReviewFailure, ...]:
        # Citation equality includes the source, claim and exact passage. A deletion can change every later index.
        pending = tuple(dict.fromkeys(c for c in draft.citations if (draft.alert_id, c) not in self._supported))
        if not pending and draft.citations:
            return ()
        answer = await self.judge.check(draft.alert_id, pending)
        rejected = {}
        for check in answer.checks:
            citation = pending[check.index]
            if check.verdict == "supported":
                self._supported.add((draft.alert_id, citation))
            else:
                rejected[citation] = check.verdict
        return tuple(
            _failure(
                ReviewCheck.QUOTE_SUPPORT,
                f"citations[{index}].claim",
                f"The quote judge returned {rejected[item]}. Limit the claim to what the passage states.",
            )
            for index, item in enumerate(draft.citations)
            if item in rejected
        )

    async def review(
        self, draft: Draft, facts: CaseFacts, sources: CaseSources, parameters: Parameters, opinion: PolicyReview
    ) -> ReviewResult:
        expected = _verify(draft, facts, sources, parameters)
        if isinstance(expected, ReviewResult):
            return expected
        failures = await self._check_citations(draft)
        if not failures:
            policies = sources.policy_texts(facts, expected)
            checked = check_review(opinion, expected, policies)
            failures = await self.narrative.check(
                draft, facts, expected, checked, policies=policies, related_alerts=sources.related_alert_ids(facts)
            )
        return ReviewResult(passed=not failures, failures=failures)
