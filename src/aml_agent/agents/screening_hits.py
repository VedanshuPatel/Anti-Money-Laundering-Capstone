"""Resolve a candidate against registry evidence under POL-SCREEN-2026 §3, Q8 and Q9."""

import re
from difflib import SequenceMatcher

from aml_agent.contracts import (
    Entity,
    HitComparison,
    Identifier,
    IdentifierMatch,
    Person,
    ScreeningFindings,
    ScreeningHit,
)
from aml_agent.policy.rulings import ScreeningRulings
from aml_agent.resilience.screening import normalize_name

DEFAULT_NAME_THRESHOLD = 0.90


def name_threshold(entity: Entity, rulings: ScreeningRulings | None) -> float:
    if rulings is None:
        return DEFAULT_NAME_THRESHOLD
    return rulings.person_name_agrees.value if isinstance(entity, Person) else rulings.company_name_agrees.value


def names_agree(left: str, right: str, threshold: float) -> bool:
    """Compare normalized names before rounding. Each source supplies its own normalization."""
    return bool(left and right) and SequenceMatcher(None, left, right, autojunk=False).ratio() >= threshold


def country(value: str | None) -> str | None:
    """OP-16: a state qualifier on US nationality does not change the country."""
    if not value or not value.strip():
        return None
    return re.sub(r"^United States \([^()]+\)$", "United States", value.strip(), flags=re.IGNORECASE).casefold()


def _match(left: object, right: object) -> IdentifierMatch:
    if left is None or right is None or not str(left).strip() or not str(right).strip():
        return IdentifierMatch.MISSING
    return IdentifierMatch.AGREE if left == right else IdentifierMatch.DIFFER


def _name_key(name: str) -> str:
    """The bank compares normalized words in sorted order, including for aliases."""
    return " ".join(sorted(normalize_name(name).split()))


def compare_hit(
    entity: Entity, hit: ScreeningHit, *, forms: tuple[str, ...] = (), threshold: float = DEFAULT_NAME_THRESHOLD
) -> HitComparison:
    """Preserve agreements, conflicts and gaps separately for downstream review."""
    names = {_name_key(name) for name in (entity.name.text, *forms)} - {""}
    aliases = {_name_key(item.text) for item in hit.aliases}
    # Only an exact alias can independently corroborate identity in place of nationality (Q8).
    alias = bool(names & aliases)
    candidates = {_name_key(hit.name.text), *aliases}
    same = (
        entity.type == hit.type
        and hit.score >= threshold
        and any(names_agree(name, candidate, threshold) for name in names for candidate in candidates)
    )
    ids = {Identifier.NAME: _match(same, True)}
    confirmed = unresolved = False
    if isinstance(entity, Person):
        dob = ids[Identifier.DATE_OF_BIRTH] = _match(entity.date_of_birth, hit.date_of_birth)
        nation = ids[Identifier.NATIONALITY] = _match(country(entity.nationality), country(hit.nationality))
        if hit.aliases:
            ids[Identifier.ALIAS] = _match(alias, True)
        confirmed = same and dob == IdentifierMatch.AGREE and (nation == IdentifierMatch.AGREE or alias)
        unresolved = same and not confirmed and IdentifierMatch.DIFFER not in (dob, nation)
    else:
        number = ids[Identifier.REGISTRATION_ID] = _match(entity.registration_id, hit.registration_id)
        region = ids[Identifier.JURISDICTION] = _match(entity.jurisdiction, hit.jurisdiction)
        # OP-32 keeps a confirmed match when one identifier agrees and the other differs.
        confirmed = same and IdentifierMatch.AGREE in (number, region)
        unresolved = same and number == region == IdentifierMatch.MISSING
    return HitComparison(
        entry_id=hit.entry_id, score=hit.score, identifiers=ids, confirmed=confirmed, unresolved=unresolved
    )


def _company_conflict(hit: HitComparison) -> Identifier | None:
    """Return the conflicting identifier, if any, for a confirmed company hit."""
    if not hit.confirmed:
        return None
    for field in (Identifier.REGISTRATION_ID, Identifier.JURISDICTION):
        if hit.identifiers.get(field) == IdentifierMatch.DIFFER:
            return field
    return None


def company_conflict_notes(findings: ScreeningFindings) -> tuple[str, ...]:
    """Factual sentences for the narrative, including matches preserved during an outage."""
    notes = []
    for party in findings.parties:
        for hit in party.hits:
            field = _company_conflict(hit)
            if field is None:
                continue
            prefix = f"{party.entity_id} matched {hit.entry_id} on company name and"
            if field == Identifier.REGISTRATION_ID:
                notes.append(f"{prefix} jurisdiction. The registration numbers differ.")
            else:
                notes.append(f"{prefix} registration number. The jurisdictions differ.")
    return tuple(notes)


def comparison_flag(entry: ScreeningHit, comparison: HitComparison) -> str | None:
    """Identify the observations the case writer should explain in the narrative."""
    if _company_conflict(comparison) is not None:
        return "screening_company_identifier_conflict"
    ids = comparison.identifiers
    if (
        entry.type == "person"
        and ids.get(Identifier.NAME) == IdentifierMatch.DIFFER
        and ids.get(Identifier.DATE_OF_BIRTH) == IdentifierMatch.AGREE
        and ids.get(Identifier.NATIONALITY) == IdentifierMatch.AGREE
    ):
        return "screening_person_name_differs"
    if not comparison.unresolved:
        return None
    # OP-09 concerns missing list data. A registry gap or conflicting number has a different basis.
    if entry.type == "company" and not (entry.registration_id or "").strip() and not (entry.jurisdiction or "").strip():
        return "screening_company_list_identifiers_missing"
    return "screening_unresolved"
