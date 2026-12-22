"""Resolve a candidate against registry evidence under POL-SCREEN-2026 §3, Q8 and Q9."""

import re

from aml_agent.contracts import Entity, HitComparison, Identifier, IdentifierMatch, Person, ScreeningHit
from aml_agent.resilience.screening import normalize_name


def country(value: str | None) -> str | None:
    """OP-16: a state qualifier on US nationality does not change the country."""
    if not value or not value.strip():
        return None
    return re.sub(r"^United States \([^()]+\)$", "United States", value.strip(), flags=re.IGNORECASE).casefold()


def _match(left: object, right: object) -> IdentifierMatch:
    if left is None or right is None or not str(left).strip() or not str(right).strip():
        return IdentifierMatch.MISSING
    return IdentifierMatch.AGREE if left == right else IdentifierMatch.DIFFER


def compare_hit(entity: Entity, hit: ScreeningHit, *, forms: tuple[str, ...] = ()) -> HitComparison:
    """Preserve agreements, conflicts and gaps separately for downstream review."""
    # The bank scores the best of the listed name and aliases. A near spelling is only a candidate.
    same = entity.type == hit.type and hit.score == 1.0
    ids = {Identifier.NAME: _match(same, True)}
    confirmed = unresolved = False
    if isinstance(entity, Person):
        dob = ids[Identifier.DATE_OF_BIRTH] = _match(entity.date_of_birth, hit.date_of_birth)
        nation = ids[Identifier.NATIONALITY] = _match(country(entity.nationality), country(hit.nationality))
        names = {normalize_name(s) for s in (entity.name.text, *forms)} - {""}
        alias = any(normalize_name(a.text) in names for a in hit.aliases)
        if hit.aliases:
            ids[Identifier.ALIAS] = _match(alias, True)
        confirmed = same and dob == IdentifierMatch.AGREE and (nation == IdentifierMatch.AGREE or alias)
        unresolved = same and not confirmed and IdentifierMatch.DIFFER not in (dob, nation)
    else:
        number = ids[Identifier.REGISTRATION_ID] = _match(entity.registration_id, hit.registration_id)
        region = ids[Identifier.JURISDICTION] = _match(entity.jurisdiction, hit.jurisdiction)
        confirmed = same and (
            number == IdentifierMatch.AGREE or (number == IdentifierMatch.MISSING and region == IdentifierMatch.AGREE)
        )
        unresolved = same and (
            number == region == IdentifierMatch.MISSING
            or (number == IdentifierMatch.DIFFER and region == IdentifierMatch.AGREE)
        )
    return HitComparison(
        entry_id=hit.entry_id, score=hit.score, identifiers=ids, confirmed=confirmed, unresolved=unresolved
    )
