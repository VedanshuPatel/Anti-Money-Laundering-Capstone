"""Read and compare individual news articles under POL-SCREEN-2026 section 7."""

import operator
import re
from collections.abc import Sequence, Set
from datetime import date

from aml_agent.agents._names import fold_text, normalize_entity_name, person_names_match
from aml_agent.agents.screening_hits import DEFAULT_NAME_THRESHOLD, country, names_agree
from aml_agent.contracts import (
    AllegationStatus,
    Article,
    ArticleFacts,
    ArticleReading,
    Entity,
    Identifier,
    OffenceKind,
    Person,
    Relevance,
    SubjectKind,
    SubjectRole,
)
from aml_agent.guardrails.article_evidence import check_article


def _identifiers(
    entity: Entity,
    published: date,
    reading: ArticleReading,
    associates: Set[str],
    threshold: float,
    *,
    age_tolerance: int = 0,
) -> tuple[list[Identifier], int | None]:
    """Return the matches and the age used for comparison, keeping the birth date local."""
    is_person = isinstance(entity, Person)
    reported_name = reading.subject_name.value or ""
    matched_name = (
        person_names_match(entity.name.text, reported_name, lambda left, right: names_agree(left, right, threshold))
        if is_person
        else names_agree(normalize_entity_name(entity.name.text), normalize_entity_name(reported_name), threshold)
    )
    if entity.type != reading.subject_kind.value or not matched_name:
        return [], None
    ids = [Identifier.NAME]
    expected_age = None
    if isinstance(entity, Person):
        dob = entity.date_of_birth
        if reading.age.value is not None and dob is not None and dob <= published:
            expected_age = published.year - dob.year - ((published.month, published.day) < (dob.month, dob.day))
            if abs(expected_age - reading.age.value) <= age_tolerance:
                ids.append(Identifier.AGE)
        if entity.city and normalize_entity_name(entity.city) == normalize_entity_name(reading.city.value or ""):
            ids.append(Identifier.CITY)
        if country(entity.nationality) and country(entity.nationality) == country(reading.nationality.value):
            ids.append(Identifier.NATIONALITY)
    else:
        if entity.registration_id and reading.registration_id.value:
            if entity.registration_id != reading.registration_id.value:
                return ids, None
            ids.append(Identifier.REGISTRATION_ID)
        if _jurisdiction_matches(entity.jurisdiction, reading.jurisdiction.value):
            ids.append(Identifier.JURISDICTION)
        if entity.registered_address and reading.city.value:
            parts = entity.registered_address.text.split(",")
            if normalize_entity_name(reading.city.value) in {normalize_entity_name(part) for part in parts}:
                ids.append(Identifier.CITY)
    if is_person:
        linked = {normalize_entity_name(a) for a in associates}
        if any(normalize_entity_name(a.value) in linked for a in reading.named_associates):
            ids.append(Identifier.NAMED_ASSOCIATE)
    elif any(person_names_match(a.value, assoc, operator.eq) for a in reading.named_associates for assoc in associates):
        ids.append(Identifier.NAMED_ASSOCIATE)
    return ids, expected_age


_US_REGIONS = frozenset({"united states", "us", "u s", "usa", "u s a"})


def _jurisdiction_matches(recorded: str | None, reported: str | None) -> bool:
    """Match a full jurisdiction or the exact state qualifier inside 'Country (State)' (preserving OP-16)."""
    if not recorded or not reported:
        return False
    reg = normalize_entity_name(recorded)
    rep = normalize_entity_name(reported)
    if reg == rep:
        return True
    match = re.fullmatch(r"(.+?)\s*\(([^()]+)\)", recorded.strip())
    if match is None:
        return False
    region, sub = normalize_entity_name(match.group(1)), normalize_entity_name(match.group(2))
    rep_flat = " ".join(rep.replace("(", " ").replace(")", " ").split())
    regions = _US_REGIONS if region == "united states" else {region}
    return rep_flat == sub or any(rep_flat in {f"{sub} {r}", f"{r} {sub}"} for r in regions)


def _identified(ids: Sequence[Identifier], reading: ArticleReading, *, min_identifiers: int = 2) -> bool:
    if reading.subject_kind.value == SubjectKind.COMPANY:
        return Identifier.NAME in ids and len(ids) >= min_identifiers
    # Section 7 counts city or nationality as one category.
    location = Identifier.CITY in ids or Identifier.NATIONALITY in ids
    return sum((Identifier.AGE in ids, location, Identifier.NAMED_ASSOCIATE in ids)) >= min_identifiers


def unmatched_age(article: ArticleFacts) -> bool:
    """The article supplies an age that was not among the matching identifiers."""
    reading = article.reading
    return (
        reading is not None
        and reading.subject_kind.value == SubjectKind.PERSON
        and reading.age.value is not None
        and Identifier.NAME in article.matched_identifiers
        and Identifier.AGE not in article.matched_identifiers
    )


def unresolved_lead(article: ArticleFacts, *, min_identifiers: int = 2) -> bool:
    """Distinguish a thin report from conflicting identifiers or a resolved allegation."""
    reading = article.reading
    if not reading or article.relevance != Relevance.DISCOUNTED or Identifier.NAME not in article.matched_identifiers:
        return False
    if unmatched_age(article) or not _active_allegation(reading):
        return False
    available = [Identifier.NAME]
    if reading.subject_kind.value == SubjectKind.COMPANY:
        if reading.registration_id.value:
            available.append(Identifier.REGISTRATION_ID)
        if reading.jurisdiction.value:
            available.append(Identifier.JURISDICTION)
    else:
        if reading.age.value is not None:
            available.append(Identifier.AGE)
        if reading.nationality.value:
            available.append(Identifier.NATIONALITY)
    if reading.city.value:
        available.append(Identifier.CITY)
    if reading.named_associates:
        available.append(Identifier.NAMED_ASSOCIATE)
    return not _identified(available, reading, min_identifiers=min_identifiers)


_OFFENCES = {
    "fraud": r"\b(?:fraud|fraudulent|defraud\w*)\b",
    "bribery": r"\b(?:bribery|bribing|bribes?|kickbacks?)\b",
    "sanctions": (
        r"\b(?:sanctions?\s+evasion|(?:evad(?:ed?|es|ing)|evasion\s+of)"
        r"(?:\s+(?:the|(?:[a-z]\.){2,}|us|uk|eu|un|ofac|international|economic|trade|financial)){0,3}"
        r"\s+sanctions?)\b"
    ),
    "laundering": (
        r"\b(?:money laundering|launder\w* (?:funds|money|proceeds)"
        r"|laundering(?=\s*(?:charges?|offen[cs]es?|counts?|investigation|allegations?)?(?:$|[,;&]|\band\b)))\b"
    ),
    "embezzlement": r"\bembezzl\w*\b",
    "tax": r"\btax evasion\b",
    "financial crime": r"\bfinancial crimes?\b",
}


def _offences(reading: ArticleReading) -> set[str]:
    text = (reading.allegation.value or "").casefold().replace("-", " ")
    return {kind for kind, pattern in _OFFENCES.items() if re.search(pattern, text)}


def covered_offence(reading: ArticleReading) -> bool | None:
    """Whether section 7 covers the alleged offence. None when the reading doesn't settle it.

    An allegation that names such a crime outright counts whatever the category says. The reader's category decides
    the rest, because no word list holds every way to describe a financial crime.
    """
    if _offences(reading):
        return True
    kind = reading.offence.value
    return None if kind is None else kind is not OffenceKind.OTHER


def _open_accusation(reading: ArticleReading) -> bool:
    return reading.subject_role.value == SubjectRole.ACCUSED and reading.status.value in {
        AllegationStatus.ALLEGED,
        AllegationStatus.CHARGED,
        AllegationStatus.CONVICTED,
    }


def _active_allegation(reading: ArticleReading) -> bool:
    return _open_accusation(reading) and covered_offence(reading) is True


def same_allegation(first: ArticleReading, second: ArticleReading) -> bool:
    """Allow a shorter description only when both readings give one charge and name the same known offences."""
    left, right = first.allegation.value, second.allegation.value
    if not left or not right:
        return left == right
    return fold_text(left) == fold_text(right) or same_charges(first, second)


def same_charges(first: ArticleReading, second: ArticleReading) -> bool:
    first_charges, second_charges = _charges(first), _charges(second)
    if len(first_charges) != 1 or len(second_charges) != 1:
        return first_charges == second_charges
    # A shorter phrase can describe one charge in a reread of the same article.
    short, long = sorted((*first_charges, *second_charges), key=len)
    return _offences(first) == _offences(second) and bool(re.search(rf"\b{re.escape(short)}\b", long))


def match_article(
    entity: Entity,
    article: Article,
    reading: ArticleReading,
    associates: Set[str],
    *,
    threshold: float = DEFAULT_NAME_THRESHOLD,
    min_identifiers: int = 2,
    age_tolerance: int = 0,
) -> ArticleFacts:
    """Check the reading before comparing it to trusted registry facts for this subject."""
    checked = check_article(reading, article)
    ids, expected_age = _identifiers(
        entity, article.published, checked, associates, threshold, age_tolerance=age_tolerance
    )
    relevant = _identified(ids, checked, min_identifiers=min_identifiers) and _active_allegation(checked)
    return ArticleFacts(
        article_id=article.article_id,
        subject_id=entity.entity_id,
        published=article.published,
        reading=checked,
        matched_identifiers=tuple(ids),
        expected_age=expected_age,
        age_match=Identifier.AGE in ids if expected_age is not None else None,
        relevance=Relevance.RELEVANT if relevant else Relevance.DISCOUNTED,
    )


# Only expand recognised modifiers. "Arson and mail fraud" has no charge of "arson fraud".
_FRAUD_MODIFIERS = frozenset(
    {
        "wire",
        "mail",
        "bank",
        "tax",
        "insurance",
        "securities",
        "mortgage",
        "credit card",
        "investment",
        "accounting",
        "loan",
        "payment",
        "health care",
        "financial",
        "consumer",
    }
)


def _charges(reading: ArticleReading) -> set[str]:
    """The charges section 7 covers, which a later article must resolve one by one.

    These are the phrases that name such a crime outright and the charges the reader listed. The rest of the wording,
    such as "related charges" or arson, is no such charge. With neither, the allegation counts as one charge.
    """
    allegation = reading.allegation.value or ""
    charges = {phrase for phrase in _phrases(allegation) if _named(phrase)}
    for item in reading.covered_charges:
        parts = _phrases(item.value)
        charges |= parts if all(map(_named, parts)) else {_plain(item.value)}
    return (charges or {_plain(allegation)}) - {""}


def _named(phrase: str) -> bool:
    return any(re.search(pattern, phrase) for pattern in _OFFENCES.values())


_LEADING_NOISE = re.compile(r"^(?:(?:a|an|the|all|every|any|single|with|of)\s+)+")


def _plain(text: str) -> str:
    """One spelling of a charge. It keeps the subtype, as withdrawing "fraud" can't identify a wire fraud case."""
    text = re.sub(r"\b(?:all|(?:charges?|offen[cs]es?|counts?)(?: of)?)\b", "", fold_text(text.replace("-", " ")))
    return _LEADING_NOISE.sub("", " ".join(text.split()).strip(" ."))


def _phrases(allegation: str) -> set[str]:
    charges = set()
    shared_fraud = False
    for part in reversed(re.split(r"[,;&]|\band\b", _plain(allegation))):
        phrase = _LEADING_NOISE.sub("", " ".join(part.strip(" .").split()))
        if not phrase:
            continue
        if shared_fraud and phrase in _FRAUD_MODIFIERS:
            phrase += " fraud"
        shared_fraud = phrase == "fraud" or phrase.endswith(" fraud")
        charges.add(phrase)
    return charges


type _Closed = dict[tuple[str, str], date]
"""The latest day each subject's charge was reported as withdrawn or cleared."""


def _closed_charges(articles: Sequence[ArticleFacts], min_identifiers: int) -> _Closed:
    closed: _Closed = {}
    for article in articles:
        reading = article.reading
        if (
            reading
            and article.published
            and reading.status.value in {AllegationStatus.CLEARED, AllegationStatus.WITHDRAWN}
            and reading.subject_role.value == SubjectRole.ACCUSED
            and _identified(article.matched_identifiers, reading, min_identifiers=min_identifiers)
        ):
            # A listed charge from elsewhere in the article may still be open.
            allegation = _plain(reading.allegation.value or "")
            stated = tuple(item for item in reading.covered_charges if _plain(item.value) in allegation)
            for kind in _charges(reading.model_copy(update={"covered_charges": stated})):
                key = (article.subject_id, kind)
                closed[key] = max(closed.get(key, date.min), article.published)
    return closed


def _resolved(article: ArticleFacts, closed: _Closed) -> bool:
    if article.reading is None or article.published is None:
        return False
    charges = _charges(article.reading)
    published = article.published
    return bool(charges) and all(closed.get((article.subject_id, k), date.min) > published for k in charges)


def base_relevance(article: ArticleFacts, *, min_identifiers: int = 2) -> Relevance:
    """Whether an article matches and states an active covered allegation before cross-article resolution."""
    if article.reading is None:
        return Relevance.DISCOUNTED
    relevant = _identified(
        article.matched_identifiers, article.reading, min_identifiers=min_identifiers
    ) and _active_allegation(article.reading)
    return Relevance.RELEVANT if relevant else Relevance.DISCOUNTED


def resolve_articles(articles: Sequence[ArticleFacts], *, min_identifiers: int = 2) -> tuple[ArticleFacts, ...]:
    """Resolve charges by subject and offence, independent of search order or the review date."""
    closed = _closed_charges(articles, min_identifiers)
    return tuple(
        article.model_copy(update={"relevance": Relevance.DISCOUNTED})
        if article.relevance == Relevance.RELEVANT and _resolved(article, closed)
        else article
        for article in articles
    )


def unclear_offences(articles: Sequence[ArticleFacts], *, min_identifiers: int = 2) -> tuple[str, ...]:
    """OP-63: articles with an open accusation against the subject and no telling whether section 7 covers it."""
    closed = _closed_charges(articles, min_identifiers)
    unclear = (
        article.article_id
        for article in articles
        if article.reading
        and _open_accusation(article.reading)
        and covered_offence(article.reading) is None
        and _identified(article.matched_identifiers, article.reading, min_identifiers=min_identifiers)
        and not _resolved(article, closed)
    )
    return tuple(dict.fromkeys(unclear))
