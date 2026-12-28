"""Search the bank's news corpus and read each article in isolation."""

import dataclasses
import operator
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from aml_agent.agents._names import normalize_entity_name, person_names_match
from aml_agent.agents.media import (
    base_relevance,
    covered_offence,
    match_article,
    resolve_articles,
    same_allegation,
    same_charges,
    unclear_offences,
    unmatched_age,
)
from aml_agent.agents.screening_hits import DEFAULT_NAME_THRESHOLD, name_threshold, names_agree
from aml_agent.contracts import (
    AdverseMedia,
    Article,
    ArticleFacts,
    ArticleReading,
    BankError,
    CallContext,
    Company,
    ConfigInvalid,
    Disagreement,
    Entity,
    Flag,
    GuardrailViolation,
    ModelCallContext,
    ModelInvalidOutput,
    ModelRefused,
    ModelTruncated,
    ModelUnavailable,
    PartyRequest,
    PartyRole,
    Person,
    Quoted,
    Relevance,
    ScreeningFindings,
    Step,
    SubjectKind,
    UntrustedText,
)
from aml_agent.guardrails.article_evidence import check_article
from aml_agent.policy.company_suffixes import CompanySuffixes, load_company_suffixes
from aml_agent.policy.rulings import ScreeningRulings
from aml_agent.ports import BankGateway, ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry

_CLAIM = ("allegation", "subject_role", "status")
"""What an article alleges. These describe one allegation, so they are never joined across two."""

OFFENCE_UNCLEAR = "article_offence_unclear"


def _subjects_match(
    left: str,
    right: str,
    kinds: tuple[SubjectKind | None, SubjectKind | None],
    compare: Callable[[str, str], bool],
) -> bool:
    if SubjectKind.COMPANY in kinds:
        return compare(normalize_entity_name(left), normalize_entity_name(right))
    return person_names_match(left, right, compare)


def _different_subjects(first: ArticleReading, second: ArticleReading) -> bool:
    names = (first.subject_name.value, second.subject_name.value)
    kinds = (first.subject_kind.value, second.subject_kind.value)
    return (None not in kinds and kinds[0] != kinds[1]) or (
        names[0] is not None
        and names[1] is not None
        and not _subjects_match(
            names[0], names[1], kinds, lambda left, right: names_agree(left, right, DEFAULT_NAME_THRESHOLD)
        )
    )


def _listed(charge: Quoted[str], known: Sequence[Quoted[str]]) -> bool:
    """Whether a longer or shorter wording of the charge is already there."""
    text = charge.value.casefold()
    return any(text in item.value.casefold() or item.value.casefold() in text for item in known)


def _fill_missing(
    first: ArticleReading, retry: ArticleReading, *, first_raw: ArticleReading, retry_raw: ArticleReading
) -> ArticleReading:
    """Keep the first answer's supported facts and fill only the missing ones, never mixing two subjects."""
    if _different_subjects(first_raw, retry_raw):
        return retry if first.subject_name.value is None and retry.subject_name.value is not None else first
    facts = [name for name in ArticleReading.model_fields if name not in ("named_associates", "covered_charges")]
    missing = {name for name in facts if getattr(first, name).value is None}
    charges = (*first.covered_charges, *(c for c in retry.covered_charges if not _listed(c, first.covered_charges)))
    if not same_allegation(first_raw, retry_raw):
        charges = first.covered_charges
        # The category belongs to its allegation. Without one, it neither starts nor blocks a replacement.
        lost = missing.intersection(_CLAIM)
        missing.difference_update(_CLAIM, {"offence"})
        if lost and all(getattr(retry, name).value is not None for name in _CLAIM):
            missing.update(_CLAIM, {"offence"})
            charges = retry.covered_charges
    updates: dict[str, Any] = {name: getattr(retry, name) for name in missing}
    known = {item.value for item in first.named_associates}
    extra = tuple(item for item in retry.named_associates if item.value not in known)
    updates["named_associates"] = (*first.named_associates, *extra)
    updates["covered_charges"] = charges
    return first.model_copy(update=updates)


@dataclasses.dataclass(frozen=True)
class ArticleReader:
    model: ModelClient
    prompts: PromptRegistry
    policy_reference: UntrustedText
    on_article: Callable[[Article], None] | None = None
    suffixes: CompanySuffixes = dataclasses.field(default_factory=load_company_suffixes)

    async def read(self, ctx: CallContext, article: Article, *, second: bool = False) -> ArticleReading | None:
        if self.on_article is not None and not second:
            self.on_article(article)
        definition = self.prompts.load("article_second_read" if second else "article_facts")
        if definition.output_model is not ArticleReading:
            raise ConfigInvalid("Invalid article prompt output model")
        call = assemble_call(
            definition,
            {
                "headline": article.headline,
                "article_text": article.text,
                "policy_reference": self.policy_reference,
            },
            ModelCallContext(
                alert_id=ctx.alert_id, step=Step.SECOND_READS if second else Step.SCREENING, agent=ctx.component
            ),
        )
        # As with documents: a fact whose quote is not in the article is asked for once more.
        kept: tuple[ArticleReading, ArticleReading] | None = None
        for _ in range(2):
            try:
                answer = (await self.model.complete(call)).parsed
            except ModelUnavailable:
                break
            except (ModelInvalidOutput, ModelTruncated, ModelRefused):
                continue
            if not isinstance(answer, ArticleReading):
                raise ConfigInvalid("Unexpected article output")
            checked = check_article(answer, article)
            if kept is not None:
                return _fill_missing(kept[0], checked, first_raw=kept[1], retry_raw=answer)
            if checked == answer:
                return checked
            kept = (checked, answer)
        return kept[0] if kept is not None else None


async def _fetch(ctx: CallContext, bank: BankGateway, article_id: str) -> Article | None:
    try:
        article = await bank.get_article(ctx, article_id)
    except BankError:
        return None
    if article.article_id != article_id:
        raise GuardrailViolation("The article returned by the bank does not match the search result")
    return article


def _changes(first: ArticleReading | None, second: ArticleReading | None) -> tuple[str, ...]:
    if first is None or second is None:
        return ("reading",)
    changed = []
    for field in ArticleReading.model_fields:
        if field == "allegation":
            differs = not same_allegation(first, second)
        elif field == "offence":
            # Fraud or financial crime is one answer for section 7. A changed allegation is already listed.
            differs = "allegation" not in changed and covered_offence(first) != covered_offence(second)
        elif field == "covered_charges":
            differs = "allegation" not in changed and not same_charges(first, second)
        elif field == "named_associates":
            differs = {a.value for a in first.named_associates} != {a.value for a in second.named_associates}
        elif field == "subject_name":
            left, right = first.subject_name.value, second.subject_name.value
            kinds = (first.subject_kind.value, second.subject_kind.value)
            differs = (left is None) != (right is None) or (
                left is not None and right is not None and not _subjects_match(left, right, kinds, operator.eq)
            )
        else:
            differs = getattr(first, field).value != getattr(second, field).value
        if differs:
            changed.append(field)
    return tuple(changed)


async def reread_articles(
    ctx: CallContext,
    bank: BankGateway,
    reader: ArticleReader,
    previous: ScreeningFindings,
    ids: Sequence[str],
    *,
    on_second_read: Callable[[str, Article | None, ArticleReading | None], None] | None = None,
) -> ScreeningFindings:
    """Step 7 checks only the deciding articles selected by the caller for a proposed close."""
    originals = {item.article_id: item.reading for item in previous.articles}
    if not set(ids).issubset(originals):
        raise GuardrailViolation("Second reads require articles in the original findings")
    changes = {item.source_id: item for item in previous.disagreements}
    for article_id in dict.fromkeys(ids):
        article = await _fetch(ctx, bank, article_id)
        second = await reader.read(ctx, article, second=True) if article else None
        checked = check_article(second, article) if article and second else None
        if on_second_read is not None:
            on_second_read(article_id, article, checked)
        if fields := _changes(originals[article_id], checked):
            changes[article_id] = Disagreement(source_id=article_id, fields=fields)
    return previous.model_copy(update={"disagreements": tuple(changes.values())})


def reevaluate_articles(
    previous: ScreeningFindings,
    overrides: Mapping[str, tuple[Article, ArticleReading]],
    requests: Sequence[PartyRequest],
    registry: Mapping[str, Entity],
    *,
    rulings: ScreeningRulings | None = None,
    directors_by_company: Mapping[str, Sequence[str]] | None = None,
    min_identifiers: int = 2,
    age_tolerance: int = 0,
) -> ScreeningFindings | None:
    """Recompute article matching using second-read article readings to test whether closure still holds."""
    associates = _associates(requests, registry, directors_by_company)
    updated: list[ArticleFacts] = []
    for item in previous.articles:
        replacement = overrides.get(item.article_id)
        if replacement is None:
            updated.append(item.model_copy(update={"relevance": base_relevance(item, min_identifiers=min_identifiers)}))
            continue
        entity = registry.get(item.subject_id)
        if entity is None:
            return None
        article, reading = replacement
        updated.append(
            match_article(
                entity,
                article,
                reading,
                associates.get(item.subject_id, set()),
                threshold=name_threshold(entity, rulings),
                min_identifiers=min_identifiers,
                age_tolerance=age_tolerance,
            )
        )
    articles = resolve_articles(updated, min_identifiers=min_identifiers)
    if any(item.relevance == Relevance.RELEVANT for item in articles):
        media_outcome = AdverseMedia.RELEVANT
    else:
        media_outcome = AdverseMedia.DISCOUNTED if articles else AdverseMedia.NONE
    flags = (
        *(flag for flag in previous.flags if flag.code != OFFENCE_UNCLEAR),
        *_unclear_flags(articles, min_identifiers),
    )
    return previous.model_copy(
        update={"articles": articles, "media_outcome": media_outcome, "disagreements": (), "flags": flags}
    )


def _unclear_flags(articles: Sequence[ArticleFacts], min_identifiers: int) -> tuple[Flag, ...]:
    unclear = unclear_offences(articles, min_identifiers=min_identifiers)
    return tuple(Flag(code=OFFENCE_UNCLEAR, subject_id=article_id) for article_id in unclear)


def _associates(
    requests: Sequence[PartyRequest],
    registry: Mapping[str, Entity],
    directors_by_company: Mapping[str, Sequence[str]] | None,
) -> dict[str, set[str]]:
    """Q10 accepts a company's owners and directors. Section 7 uses only directorships for a person."""
    names: dict[str, set[str]] = {}
    for party in requests:
        person = registry.get(party.entity_id)
        if not isinstance(person, Person) or not {PartyRole.DIRECTOR, PartyRole.OWNER}.intersection(party.role):
            continue
        for company_id in party.found_through:
            company = registry.get(company_id)
            if isinstance(company, Company):
                names.setdefault(company_id, set()).add(person.name.text)
                # Ownership merges roles across companies. Only an unambiguous request can stand alone.
                if directors_by_company is not None:
                    directs = party.entity_id in directors_by_company.get(company_id, ())
                else:
                    directs = PartyRole.DIRECTOR in party.role and (
                        PartyRole.OWNER not in party.role or len(party.found_through) == 1
                    )
                if directs:
                    names.setdefault(party.entity_id, set()).add(company.name.text)
    return names


async def review_news(
    ctx: CallContext,
    bank: BankGateway,
    reader: ArticleReader,
    queries: Mapping[str, tuple[str, ...]],
    requests: Sequence[PartyRequest],
    registry: Mapping[str, Entity],
    flags: list[Flag],
    rulings: ScreeningRulings | None = None,
    directors_by_company: Mapping[str, Sequence[str]] | None = None,
    *,
    min_identifiers: int = 2,
    age_tolerance: int = 0,
) -> tuple[tuple[ArticleFacts, ...], AdverseMedia]:
    # The bank compares lowercase substrings. Keep the first spelling and every subject for a shared query.
    subjects: dict[str, dict[str, None]] = {}
    spellings: dict[str, str] = {}

    def add_query(name: str, subject: str) -> None:
        spelling = spellings.setdefault(name.lower(), name)
        subjects.setdefault(spelling, {})[subject] = None

    for subject, forms in queries.items():
        if subject not in registry or registry[subject].entity_id != subject:
            flags.append(Flag(code="media_search_incomplete", subject_id=subject))
            continue
        for name in forms:
            add_query(name, subject)
            if isinstance(registry[subject], Company) and (stem := reader.suffixes.stem(name)):
                add_query(stem, subject)

    by_article: dict[str, dict[str, None]] = {}
    for name, ids in subjects.items():
        try:
            response = await bank.search_media(ctx, name) if len(name.strip()) >= 3 else None
        except BankError:
            response = None
        if response is None or response.invalid:
            flags.extend(Flag(code="media_search_incomplete", subject_id=subject) for subject in ids)
        if response is None:
            continue
        for hit in response.results:
            by_article.setdefault(hit.article_id, {}).update(ids)

    associates = _associates(requests, registry, directors_by_company)
    facts: list[ArticleFacts] = []
    for article_id, targets in by_article.items():
        article = await _fetch(ctx, bank, article_id)
        reading = await reader.read(ctx, article) if article else None
        if article is None or reading is None:
            flags.append(Flag(code="article_unreadable", subject_id=article_id))
            facts.extend(
                ArticleFacts(
                    article_id=article_id,
                    subject_id=subject,
                    published=article.published if article else None,
                    reading=None,
                    matched_identifiers=(),
                    relevance=Relevance.DISCOUNTED,
                )
                for subject in targets
            )
            continue
        for subject in targets:
            entity = registry[subject]
            item = match_article(
                entity,
                article,
                reading,
                associates.get(subject, set()),
                threshold=name_threshold(entity, rulings),
                min_identifiers=min_identifiers,
                age_tolerance=age_tolerance,
            )
            if isinstance(entity, Person) and entity.date_of_birth is None and unmatched_age(item):
                flags.append(Flag(code="media_birth_date_missing", subject_id=subject))
            facts.append(item)
    articles = resolve_articles(facts, min_identifiers=min_identifiers)
    flags.extend(_unclear_flags(articles, min_identifiers))
    if any(item.relevance == Relevance.RELEVANT for item in articles):
        return articles, AdverseMedia.RELEVANT
    return articles, AdverseMedia.DISCOUNTED if articles else AdverseMedia.NONE
