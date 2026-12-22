"""Resolve a run's party requests against the active screening procedure."""

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from aml_agent.agents.articles import ArticleReader, reread_articles, review_news
from aml_agent.agents.screening_hits import compare_hit, comparison_flag, name_threshold
from aml_agent.contracts import (
    AdverseMedia,
    ArticleFacts,
    CallContext,
    ConfigInvalid,
    EffectiveOwner,
    Entity,
    Flag,
    GuardrailViolation,
    HitComparison,
    PartyCheck,
    PartyRequest,
    PartyResult,
    Person,
    ScreeningFindings,
    ScreeningHit,
    ScreeningResult,
)
from aml_agent.policy.rulings import ScreeningRulings
from aml_agent.resilience.screening import ScreeningSession, Search, normalize_name

_PRECEDENCE = (
    ScreeningResult.UNAVAILABLE,
    ScreeningResult.CONFIRMED_MATCH,
    ScreeningResult.POSSIBLE_MATCH_DISCOUNTED,
    ScreeningResult.CLEAR,
)


@dataclass(frozen=True)
class ScreeningParameters:
    """Edition and attempt budget supplied by the edition check."""

    policy_id: str
    max_attempts: int


# Client Q1 fixes the screening edition independently of the alert procedure.
_IN_SCOPE = ScreeningParameters("POL-SCREEN-2026", max_attempts=3)


def _status(hits: Sequence[HitComparison], incomplete: bool) -> ScreeningResult:
    if incomplete:
        return ScreeningResult.UNAVAILABLE
    if any(hit.confirmed for hit in hits):
        return ScreeningResult.CONFIRMED_MATCH
    return ScreeningResult.POSSIBLE_MATCH_DISCOUNTED if hits else ScreeningResult.CLEAR


def name_forms(party: PartyRequest) -> tuple[str, ...]:
    """Include the registry spelling and any plain-letter spelling once."""
    forms: dict[str, None] = {}
    for name in (party.name, *party.name_forms):
        text = name.text.strip()
        forms[text] = None
        plain = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
        forms[plain] = None
    return tuple(forms)


async def _screen(
    party: PartyRequest,
    entity: Entity | None,
    session: ScreeningSession,
    alert_id: str,
    parameters: ScreeningParameters,
    cache: dict[str, Search],
    flags: list[Flag],
    rulings: ScreeningRulings | None,
) -> PartyResult:
    if entity is None or entity.entity_id != party.entity_id:
        flags.append(Flag(code="screening_registry_missing", subject_id=party.entity_id))
        return PartyResult(
            entity_id=party.entity_id,
            status=ScreeningResult.UNAVAILABLE,
            attempts=(),
            list_version=None,
            hits=(),
            found_through=party.found_through,
        )
    forms = name_forms(party)
    searches: dict[str, Search] = {}
    for name in forms:
        key = normalize_name(name)
        if key not in cache:
            cache[key] = await session.search(alert_id, name, max_attempts=parameters.max_attempts)
        searches[key] = cache[key]
    entries: dict[str, ScreeningHit] = {}
    version = None
    incomplete = False
    for search in searches.values():
        response = search.response
        if response is None:
            incomplete = True
            flags.append(Flag(code=search.failure or "screening_invalid", subject_id=party.entity_id))
            continue
        version = response.list_version
        incomplete |= bool(response.invalid)
        if response.invalid:
            flags.append(Flag(code="screening_invalid", subject_id=party.entity_id))
        for hit in response.hits:
            if hit.entry_id not in entries or hit.score > entries[hit.entry_id].score:
                entries[hit.entry_id] = hit
    threshold = name_threshold(entity, rulings)
    hits = tuple(compare_hit(entity, hit, forms=forms, threshold=threshold) for hit in entries.values())
    for comparison in hits:
        if code := comparison_flag(entries[comparison.entry_id], comparison):
            flags.append(Flag(code=code, subject_id=party.entity_id))
    return PartyResult(
        entity_id=party.entity_id,
        status=_status(hits, incomplete),
        attempts=tuple(a for s in searches.values() for a in s.attempts),
        list_version=version,
        hits=hits,
        found_through=party.found_through,
    )


async def run(
    requests: Sequence[PartyRequest],
    *,
    alert_id: str,
    session: ScreeningSession,
    review_date: date,
    registry: Mapping[str, Entity],
    parameters: ScreeningParameters | None = None,
    rulings: ScreeningRulings | None = None,
    owners_by_entity: Mapping[str, Sequence[EffectiveOwner]] | None = None,
    directors_by_company: Mapping[str, Sequence[str]] | None = None,
    reader: ArticleReader | None = None,
    previous: ScreeningFindings | None = None,
    second_read_ids: Sequence[str] = (),
) -> ScreeningFindings | None:
    """Return None only when Q1 stops this alert before screening. No draft is due in that case."""
    if review_date < date(2025, 1, 1):
        await session.journal.record_exception(alert_id, "review_date_out_of_range", "Review date precedes 2025-01-01")
        return None
    if parameters is not None and parameters != _IN_SCOPE:
        raise ConfigInvalid("All in-scope reviews require POL-SCREEN-2026 with three attempts")
    if second_read_ids and previous is None:
        raise GuardrailViolation("Second reads require the original screening findings")
    ctx = CallContext(alert_id=alert_id, component="screening")
    if previous is not None:
        if not second_read_ids:
            return previous
        if reader is None:
            raise ConfigInvalid("Second reads require an article reader")
        return await reread_articles(ctx, session.bank, reader, previous, second_read_ids)
    parameters = _IN_SCOPE
    parties: list[PartyResult] = []
    flags: list[Flag] = []
    cache: dict[str, Search] = {}
    queries = {p.entity_id: name_forms(p) for p in requests if PartyCheck.MEDIA in p.checks}
    if queries and reader is None:
        raise ConfigInvalid("Media checks require an article reader")
    for party in requests:
        if PartyCheck.SCREEN not in party.checks:
            continue
        entity = registry.get(party.entity_id)
        parties.append(await _screen(party, entity, session, alert_id, parameters, cache, flags, rulings))
    statuses = {party.status for party in parties}
    listed = {
        p.entity_id
        for p in parties
        if isinstance(registry.get(p.entity_id), Person) and any(hit.confirmed for hit in p.hits)
    }
    articles: tuple[ArticleFacts, ...] = ()
    media_outcome = AdverseMedia.NONE
    if reader and queries:
        articles, media_outcome = await review_news(
            ctx, session.bank, reader, queries, requests, registry, flags, rulings, directors_by_company
        )
    return ScreeningFindings(
        parties=tuple(parties),
        outcome=next((s for s in _PRECEDENCE if s in statuses), ScreeningResult.CLEAR),
        listed_ownership_by_entity={
            holder: sum((owner.pct for owner in owners if owner.owner_id in listed), Fraction())
            for holder, owners in (owners_by_entity or {}).items()
        },
        articles=articles,
        media_outcome=media_outcome,
        flags=tuple(dict.fromkeys(flags)),
    )
