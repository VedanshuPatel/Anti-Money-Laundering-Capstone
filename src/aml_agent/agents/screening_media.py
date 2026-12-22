"""Resolve a run's party requests against the active screening procedure."""

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from aml_agent.agents.articles import ArticleReader, review_news
from aml_agent.agents.screening_hits import compare_hit
from aml_agent.contracts import (
    AdverseMedia,
    CallContext,
    ConfigInvalid,
    EffectiveOwner,
    Entity,
    Flag,
    HitComparison,
    PartyCheck,
    PartyRequest,
    PartyResult,
    Person,
    ScreeningFindings,
    ScreeningHit,
    ScreeningResult,
)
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
    score_above: float | None = None

    def __post_init__(self) -> None:
        if self.policy_id == "POL-SCREEN-2024":
            if self.max_attempts != 2 or self.score_above != 0.9:
                raise ConfigInvalid("Unexpected legacy screening parameters")
        elif self.policy_id != "POL-SCREEN-2026" or self.max_attempts != 3 or self.score_above is not None:
            raise ConfigInvalid("Unknown screening edition or parameters")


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
    if parameters.score_above is None:
        hits = tuple(compare_hit(entity, hit, forms=forms) for hit in entries.values())
    else:
        hits = tuple(
            HitComparison(
                entry_id=h.entry_id, score=h.score, identifiers={}, confirmed=h.score > parameters.score_above
            )
            for h in entries.values()
        )
    for hit in hits:
        if not hit.unresolved:
            continue
        entry = entries[hit.entry_id]
        # OP-09 concerns missing list data. A registry gap or conflicting number has a different basis.
        code = "screening_unresolved"
        if (
            entry.type == "company"
            and not (entry.registration_id or "").strip()
            and not (entry.jurisdiction or "").strip()
        ):
            code = "screening_company_list_identifiers_missing"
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
    owners_by_entity: Mapping[str, Sequence[EffectiveOwner]] | None = None,
    direct_payee_id: str | None = None,
    reader: ArticleReader | None = None,
) -> ScreeningFindings | None:
    """Return None only when Q1 stops this alert before screening. No draft is due in that case."""
    if review_date < date(2025, 1, 1):
        await session.journal.record_exception(alert_id, "review_date_out_of_range", "Review date precedes 2025-01-01")
        return None
    expected = (
        ScreeningParameters("POL-SCREEN-2024", max_attempts=2, score_above=0.9)
        if review_date < date(2026, 1, 1)
        else ScreeningParameters("POL-SCREEN-2026", max_attempts=3)
    )
    if parameters is not None and parameters != expected:
        raise ConfigInvalid("Screening parameters do not match the review date")
    parameters = expected
    parties: list[PartyResult] = []
    flags: list[Flag] = []
    cache: dict[str, Search] = {}
    if parameters.policy_id == "POL-SCREEN-2024":
        requests = tuple(p for p in requests if p.entity_id == direct_payee_id and PartyCheck.SCREEN in p.checks)
        if len(requests) != 1:
            raise ConfigInvalid("The 2024 edition requires one identified direct payee")
    queries = {
        p.entity_id: name_forms(p)
        for p in requests
        if parameters.policy_id == "POL-SCREEN-2026" and PartyCheck.MEDIA in p.checks
    }
    if queries and reader is None:
        raise ConfigInvalid("Media checks require an article reader")
    for party in requests:
        if PartyCheck.SCREEN not in party.checks:
            continue
        entity = registry.get(party.entity_id)
        parties.append(await _screen(party, entity, session, alert_id, parameters, cache, flags))
    statuses = {party.status for party in parties}
    listed = {
        p.entity_id
        for p in parties
        if isinstance(registry.get(p.entity_id), Person) and any(hit.confirmed for hit in p.hits)
    }
    articles, media_outcome = (), AdverseMedia.NONE
    if reader and queries:
        ctx = CallContext(alert_id=alert_id, component="screening")
        articles, media_outcome = await review_news(ctx, session.bank, reader, queries, requests, registry)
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
