"""Resolve a run's party requests against the active screening procedure."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from aml_agent.agents.screening_hits import compare_hit
from aml_agent.contracts import (
    AdverseMedia,
    Entity,
    HitComparison,
    PartyCheck,
    PartyRequest,
    PartyResult,
    ScreeningFindings,
    ScreeningResult,
)
from aml_agent.resilience.screening import ScreeningSession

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


def _status(hits: Sequence[HitComparison], incomplete: bool) -> ScreeningResult:
    if incomplete:
        return ScreeningResult.UNAVAILABLE
    if any(hit.confirmed for hit in hits):
        return ScreeningResult.CONFIRMED_MATCH
    return ScreeningResult.POSSIBLE_MATCH_DISCOUNTED if hits else ScreeningResult.CLEAR


async def run(
    requests: Sequence[PartyRequest],
    *,
    alert_id: str,
    session: ScreeningSession,
    parameters: ScreeningParameters,
    registry: Mapping[str, Entity],
) -> ScreeningFindings:
    """Search each requested party and retain its own result even during an outage."""
    parties: list[PartyResult] = []
    for party in requests:
        if PartyCheck.SCREEN not in party.checks:
            continue
        entity = registry[party.entity_id]
        search = await session.search(alert_id, party.name.text, max_attempts=parameters.max_attempts)
        response = search.response
        hits = tuple(compare_hit(entity, hit) for hit in response.hits) if response else ()
        parties.append(
            PartyResult(
                entity_id=party.entity_id,
                status=_status(hits, response is None or bool(response.invalid)),
                attempts=search.attempts,
                list_version=response.list_version if response else None,
                hits=hits,
            )
        )
    statuses = {party.status for party in parties}
    return ScreeningFindings(
        parties=tuple(parties),
        outcome=next((s for s in _PRECEDENCE if s in statuses), ScreeningResult.CLEAR),
        listed_ownership_by_entity={},
        articles=(),
        media_outcome=AdverseMedia.NONE,
    )
