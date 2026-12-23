"""One rule function per reason code and edition, and the table that says which edition uses which (plan §5, §6).

A rule is a pure function from the case facts to a verdict. It reports what it read in `inputs` and never decides
what a missing fact means for the alert: `engine.py` lists those as failed checks.
"""

from collections.abc import Callable, Iterable, Mapping
from fractions import Fraction
from typing import Final

from aml_agent.contracts import (
    ActivityFit,
    AdverseMedia,
    CaseFacts,
    JsonScalar,
    PartyResult,
    PartyRole,
    ReasonCode,
    RelatedParty,
    ScreeningResult,
    Source,
    SourceSystem,
    StopReason,
    Verdict,
    VerdictStatus,
)
from aml_agent.policy.authority import payee_authority_2025, payee_authority_2026
from aml_agent.policy.editions import Parameters
from aml_agent.policy.funnel import recount
from aml_agent.policy.settings_table import (
    Alert2025Parameters,
    Alert2026Parameters,
    Screen2026Parameters,
)

type Rule = Callable[[CaseFacts, Parameters], Verdict]


# ---------- shared parts ----------
def _verdict(
    code: ReasonCode,
    rules: str,
    applies: bool,
    inputs: Mapping[str, JsonScalar],
    evidence: Iterable[Source] = (),
) -> Verdict:
    return Verdict(
        code=code,
        rule_id=f"{rules}.{code}",
        status=VerdictStatus.APPLIES if applies else VerdictStatus.DOES_NOT_APPLY,
        inputs=inputs,
        evidence=tuple(dict.fromkeys(evidence)),
    )


def _listed(ids: Iterable[str]) -> str:
    return ", ".join(sorted(ids))


def numbers[P](parameters: object, kind: type[P]) -> P:
    """The edition's numbers as the kind its rules need. A mismatch is a bug in the rule table."""
    if not isinstance(parameters, kind):
        raise TypeError(f"these rules need {kind.__name__}, not {type(parameters).__name__}")
    return parameters


def related_on_path(facts: CaseFacts) -> dict[str, RelatedParty]:
    """The related parties on the path, by ID. The customer is not related to itself."""
    path = set(facts.flow.path) - {facts.alert.customer_id}
    return {party.entity_id: party for party in facts.ownership.related if party.entity_id in path}


# ---------- round-tripping ----------
def _round_tripping(facts: CaseFacts, parameters: Parameters, holders: int, needed: int, counted: str) -> Verdict:
    """The path must end, not break off, at the customer or a related party, disclosed or not."""
    path, customer = facts.flow.path, facts.alert.customer_id
    related = related_on_path(facts)
    last = path[-1]
    ends_with = (
        "customer" if last == customer and len(path) > 1 else "related_party" if last in related else "other_party"
    )
    complete = facts.flow.stop_reason is not StopReason.INCOMPLETE
    evidence = [hop.source for hop in facts.flow.hops]
    if last in related:
        evidence += related[last].source_edges
    return _verdict(
        ReasonCode.ROUND_TRIPPING,
        parameters.alert_rules,
        complete and ends_with != "other_party" and holders >= needed,
        {"ends_with": ends_with, "last_holder": last, counted: holders, "needed": needed, "path_complete": complete},
        evidence,
    )


def round_tripping_2025(facts: CaseFacts, parameters: Parameters) -> Verdict:
    """Funds pass through two or more other holders and then end with the customer or a related party (OP-11)."""
    final_counts = parameters.rulings.round_trip.final_holder_2025.value == "counted"
    between = facts.flow.path[1:] if final_counts else facts.flow.path[1:-1]
    others = len(set(between) - {facts.alert.customer_id})
    needed = numbers(parameters.alert, Alert2025Parameters).round_trip_min_intermediaries
    return _round_tripping(facts, parameters, others, needed, "other_holders")


def round_tripping_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    """The path has three or more holders and ends with the customer or a related party (OP-10)."""
    different = parameters.rulings.round_trip.holders_2026.value == "different"
    holders = len(set(facts.flow.path)) if different else len(facts.flow.path)
    needed = numbers(parameters.alert, Alert2026Parameters).round_trip_min_holders
    return _round_tripping(facts, parameters, holders, needed, "holders")


# ---------- undisclosed related party ----------
def undisclosed_related_party(facts: CaseFacts, parameters: Parameters) -> Verdict:
    """Any related party on the path that the KYC profile doesn't disclose.

    Both editions' §5 say the same. Where their §3 differs, on who is related and what counts as disclosed, Ownership
    has applied the edition in force. A party whose disclosure could not be checked is never called undisclosed.
    """
    related = related_on_path(facts)
    undisclosed = [party for party in related.values() if party.disclosed is False]
    return _verdict(
        ReasonCode.UNDISCLOSED_RELATED_PARTY,
        parameters.alert_rules,
        bool(undisclosed),
        {
            "related": _listed(related),
            "undisclosed": _listed(party.entity_id for party in undisclosed),
            "not_checked": _listed(key for key, party in related.items() if party.disclosed is None),
        },
        [edge for party in related.values() for edge in party.source_edges],
    )


# ---------- funnel ----------
def funnel_activity_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    """The counts, the outflow and the KYC comparison must all hold (client, Q12). For unclear KYC text see OP-30."""
    code, rules = ReasonCode.FUNNEL_ACTIVITY, parameters.alert_rules
    funnel = facts.flow.funnel
    if funnel is None or not funnel.raw_counts_met:
        raw = None if funnel is None else False
        return _verdict(code, rules, False, {"raw_counts_met": raw}, [] if funnel is None else [funnel.source])
    edition = numbers(parameters.alert, Alert2026Parameters)
    span = recount(funnel, facts.ownership.funnel_senders, edition, parameters.rulings).span
    judgment = facts.documents.activity_judgment
    fits = judgment.judgment if judgment is not None else None
    unclear_applies = parameters.rulings.funnel.unclear_activity.value == "applies"
    unexplained = fits is ActivityFit.INCONSISTENT or (fits is ActivityFit.UNCLEAR and unclear_applies)
    inputs: dict[str, JsonScalar] = {"raw_counts_met": True, "activity": fits.value if fits is not None else None}
    if span is not None:
        inputs |= {
            "first_credit": span.first.isoformat(),
            "last_credit": span.last.isoformat(),
            "credits": span.credits,
            "individuals": span.senders,
            "total": str(span.total),
            "outflow_pct": str(span.outflow_pct),
        }
    return _verdict(code, rules, span is not None and span.met and unexplained, inputs, [funnel.source])


# ---------- sanctions ----------
def _confirmed(facts: CaseFacts) -> dict[str, PartyResult]:
    """A failed spelling can make a party unavailable without undoing a confirmed hit on another spelling."""
    return {
        party.entity_id: party
        for party in facts.screening.parties
        if party.status is ScreeningResult.CONFIRMED_MATCH or any(hit.confirmed for hit in party.hits)
    }


def _screening_sources(parties: Iterable[PartyResult]) -> list[Source]:
    return [
        Source(system=SourceSystem.SCREENING, record_id=attempt.search_id, as_of=None, retrieved_at=attempt.at)
        for party in parties
        for attempt in party.attempts
        if attempt.search_id
    ]


def _path_entities(facts: CaseFacts, parameters: Parameters) -> set[str]:
    """The entities §5 means by "a flow-path entity", the customer among them (OP-14)."""
    entities = set(facts.flow.path)
    if parameters.rulings.sanctions.customer_is_path_entity.value:
        return entities
    return entities - {facts.alert.customer_id}


def _listed_holdings(facts: CaseFacts, parameters: Parameters) -> dict[tuple[str, str], Fraction]:
    """What each confirmed listed person holds of each path entity, as (entity, person) to percent."""
    confirmed = _confirmed(facts)
    return {
        (entity, owner.owner_id): owner.pct
        for entity in sorted(_path_entities(facts, parameters))
        for owner in facts.ownership.owners_by_entity.get(entity, ())
        if owner.owner_id in confirmed
    }


def _exposure(facts: CaseFacts, parameters: Parameters) -> tuple[set[str], str | None, Fraction]:
    """The path entities that are themselves listed, and the entity listed persons together hold most of."""
    combined: dict[str, Fraction] = {}
    for (entity, _), pct in _listed_holdings(facts, parameters).items():
        combined[entity] = combined.get(entity, Fraction()) + pct
    most = max(combined, key=lambda entity: combined[entity], default=None)
    return _path_entities(facts, parameters) & set(_confirmed(facts)), most, combined[most] if most else Fraction()


def _exposed(facts: CaseFacts, parameters: Parameters) -> bool:
    listed, _, combined = _exposure(facts, parameters)
    needed = numbers(parameters.screening, Screen2026Parameters).sanctions_exposure_min_pct
    return bool(listed) or combined >= needed


def sanctions_exposure_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    """A path entity is itself a confirmed match, or listed persons together hold half of one."""
    listed, entity, combined = _exposure(facts, parameters)
    return _verdict(
        ReasonCode.SANCTIONS_EXPOSURE,
        parameters.screening_rules,
        _exposed(facts, parameters),
        {"listed_entities": _listed(listed), "held_entity": entity, "combined_pct": str(combined)},
        _screening_sources(_confirmed(facts).values()),
    )


def listed_party_interest_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    """A listed person holds a tenth of a path entity or directs one, and `sanctions_exposure` does not apply."""
    needed = numbers(parameters.screening, Screen2026Parameters).listed_party_min_pct
    confirmed = _confirmed(facts)
    holders = {person for (_, person), pct in _listed_holdings(facts, parameters).items() if pct >= needed}
    directors = {
        request.entity_id
        for request in facts.ownership.party_requests
        if PartyRole.DIRECTOR in request.role and request.entity_id in confirmed
    }
    exposed = _exposed(facts, parameters)
    return _verdict(
        ReasonCode.LISTED_PARTY_INTEREST,
        parameters.screening_rules,
        bool(holders | directors) and not exposed,
        {"listed_owners": _listed(holders), "listed_directors": _listed(directors), "sanctions_exposure": exposed},
        _screening_sources(confirmed.values()),
    )


# ---------- screening outage and news ----------
def failed_service_attempts(facts: CaseFacts, party: PartyResult, max_attempts: int) -> int:
    """Count attempts only for an outage, including an interrupted final reservation (R-09)."""
    if party.status is not ScreeningResult.UNAVAILABLE:
        return 0
    if any(
        flag.code == "screening_final_attempt_interrupted" and flag.subject_id == party.entity_id
        for flag in facts.screening.flags
    ):
        return max(max_attempts, len(party.attempts) + 1)
    if any(
        attempt.n == max_attempts and (attempt.http_status is None or attempt.http_status >= 500)
        for attempt in party.attempts
    ):
        return len(party.attempts)
    return 0


def screening_unavailable_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    """The service could not return a result for a party after the permitted attempts (§6)."""
    failed = []
    attempts = 0
    for party in facts.screening.parties:
        if count := failed_service_attempts(facts, party, parameters.screening.max_attempts):
            failed.append(party)
            attempts += count
    return _verdict(
        ReasonCode.SCREENING_UNAVAILABLE,
        parameters.screening_rules,
        bool(failed),
        {"parties": _listed(party.entity_id for party in failed), "attempts": attempts},
        _screening_sources(failed),
    )


def adverse_media_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    """At least one reviewed article is relevant (§7)."""
    outcome = facts.screening.media_outcome
    return _verdict(
        ReasonCode.ADVERSE_MEDIA,
        parameters.screening_rules,
        outcome is AdverseMedia.RELEVANT,
        {"outcome": outcome.value, "articles_reviewed": len({item.article_id for item in facts.screening.articles})},
    )


# ---------- the rule table ----------
RULES: Final[Mapping[str, Mapping[ReasonCode, Rule]]] = {
    "POL-ALERT-2025": {
        ReasonCode.PAYEE_AUTHORITY: payee_authority_2025,
        ReasonCode.ROUND_TRIPPING: round_tripping_2025,
        ReasonCode.UNDISCLOSED_RELATED_PARTY: undisclosed_related_party,
    },
    "POL-ALERT-2026": {
        ReasonCode.PAYEE_AUTHORITY: payee_authority_2026,
        ReasonCode.ROUND_TRIPPING: round_tripping_2026,
        ReasonCode.UNDISCLOSED_RELATED_PARTY: undisclosed_related_party,
        ReasonCode.FUNNEL_ACTIVITY: funnel_activity_2026,
    },
    "POL-SCREEN-2024": {},  # it defines no reason code: OP-04, BP-08
    "POL-SCREEN-2026": {
        ReasonCode.SANCTIONS_EXPOSURE: sanctions_exposure_2026,
        ReasonCode.LISTED_PARTY_INTEREST: listed_party_interest_2026,
        ReasonCode.ADVERSE_MEDIA: adverse_media_2026,
        ReasonCode.SCREENING_UNAVAILABLE: screening_unavailable_2026,
    },
}
"""Every reason code each edition defines."""
