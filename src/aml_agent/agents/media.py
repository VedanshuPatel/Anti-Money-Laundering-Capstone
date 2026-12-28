"""Read and compare individual news articles under POL-SCREEN-2026 section 7."""

import re
import unicodedata
from collections.abc import Sequence, Set
from datetime import date

from aml_agent.agents.screening_hits import DEFAULT_NAME_THRESHOLD, country, names_agree
from aml_agent.contracts import (
    AllegationStatus,
    Article,
    ArticleFacts,
    ArticleReading,
    Entity,
    Identifier,
    Person,
    Relevance,
    SubjectKind,
    SubjectRole,
)
from aml_agent.guardrails.article_evidence import check_article

_HONORIFICS = re.compile(r"^(?:mr|mrs|ms|miss|mx|dr|prof|sir|dame)\.?\s+", re.IGNORECASE)


def _key(name: str) -> str:
    letters = unicodedata.normalize("NFD", name.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def _subject_key(name: str, is_person: bool) -> str:
    cleaned = _key(name)
    return _HONORIFICS.sub("", cleaned) if is_person else cleaned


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
    if entity.type != reading.subject_kind.value or not names_agree(
        _subject_key(entity.name.text, is_person),
        _subject_key(reading.subject_name.value or "", is_person),
        threshold,
    ):
        return [], None
    ids = [Identifier.NAME]
    expected_age = None
    if isinstance(entity, Person):
        dob = entity.date_of_birth
        if reading.age.value is not None and dob is not None and dob <= published:
            expected_age = published.year - dob.year - ((published.month, published.day) < (dob.month, dob.day))
            if abs(expected_age - reading.age.value) <= age_tolerance:
                ids.append(Identifier.AGE)
        if entity.city and _key(entity.city) == _key(reading.city.value or ""):
            ids.append(Identifier.CITY)
        if country(entity.nationality) and country(entity.nationality) == country(reading.nationality.value):
            ids.append(Identifier.NATIONALITY)
    else:
        if entity.registration_id and reading.registration_id.value:
            if entity.registration_id != reading.registration_id.value:
                return ids, None
            ids.append(Identifier.REGISTRATION_ID)
        if entity.jurisdiction and _key(entity.jurisdiction) == _key(reading.jurisdiction.value or ""):
            ids.append(Identifier.JURISDICTION)
        if entity.registered_address and reading.city.value:
            parts = entity.registered_address.text.split(",")
            if _key(reading.city.value) in {_key(part) for part in parts}:
                ids.append(Identifier.CITY)
    linked = {_key(a) for a in associates}
    if any(_key(a.value) in linked for a in reading.named_associates):
        ids.append(Identifier.NAMED_ASSOCIATE)
    return ids, expected_age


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
    "laundering": r"\b(?:money laundering|launder\w* (?:funds|money|proceeds))\b",
    "embezzlement": r"\bembezzl\w*\b",
    "tax": r"\btax evasion\b",
    "financial crime": r"\bfinancial crimes?\b",
}


def _offences(reading: ArticleReading) -> set[str]:
    text = (reading.allegation.value or "").casefold().replace("-", " ")
    return {kind for kind, pattern in _OFFENCES.items() if re.search(pattern, text)}


def _active_allegation(reading: ArticleReading) -> bool:
    return (
        reading.subject_role.value == SubjectRole.ACCUSED
        and reading.status.value in {AllegationStatus.ALLEGED, AllegationStatus.CHARGED, AllegationStatus.CONVICTED}
        and bool(_offences(reading))
    )


def same_allegation(first: ArticleReading, second: ArticleReading) -> bool:
    """Allow a shorter description only when both readings identify the same known offences."""
    left, right = first.allegation.value, second.allegation.value
    if not left or not right:
        return left == right
    if _key(left) == _key(right):
        return True
    first_charges, second_charges = _charges(first), _charges(second)
    if len(first_charges) != 1 or len(second_charges) != 1:
        return bool(first_charges and first_charges == second_charges)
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
    """A later article must resolve the specific charge. A shared crime category is insufficient."""
    text = _key((reading.allegation.value or "").replace("-", " "))
    # Keep subtypes across articles. A generic fraud withdrawal cannot identify a wire fraud case.
    text = re.sub(r"\b(?:all|(?:charges?|offen[cs]es?|counts?)(?: of)?)\b", "", text)
    charges = set()
    shared_fraud = False
    for part in reversed(re.split(r"[,;&]|\band\b", text)):
        phrase = " ".join(part.strip(" .").split())
        if not phrase:
            continue
        if shared_fraud and phrase in _FRAUD_MODIFIERS:
            phrase += " fraud"
        shared_fraud = phrase == "fraud" or phrase.endswith(" fraud")
        if any(re.search(pattern, phrase) for pattern in _OFFENCES.values()):
            charges.add(phrase)
    return charges


def resolve_articles(articles: Sequence[ArticleFacts], *, min_identifiers: int = 2) -> tuple[ArticleFacts, ...]:
    """Resolve charges by subject and offence, independent of search order or the review date."""
    closed: dict[tuple[str, str], date] = {}
    for article in articles:
        reading = article.reading
        if (
            reading
            and article.published
            and reading.status.value in {AllegationStatus.CLEARED, AllegationStatus.WITHDRAWN}
            and reading.subject_role.value == SubjectRole.ACCUSED
            and _identified(article.matched_identifiers, reading, min_identifiers=min_identifiers)
        ):
            for kind in _charges(reading):
                key = (article.subject_id, kind)
                closed[key] = max(closed.get(key, date.min), article.published)

    results = []
    for article in articles:
        if article.relevance == Relevance.RELEVANT and article.reading and article.published:
            offences = _charges(article.reading)
            if offences and all(closed.get((article.subject_id, k), date.min) > article.published for k in offences):
                article = article.model_copy(update={"relevance": Relevance.DISCOUNTED})
        results.append(article)
    return tuple(results)
