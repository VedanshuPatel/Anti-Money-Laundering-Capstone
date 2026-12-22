"""Read and compare individual news articles under POL-SCREEN-2026 section 7."""

import unicodedata
from collections.abc import Set
from datetime import date

from aml_agent.agents.screening_hits import country
from aml_agent.contracts import Article, ArticleFacts, ArticleReading, Entity, Identifier, Person, Relevance
from aml_agent.guardrails.article_evidence import check_article


def _key(name: str) -> str:
    letters = unicodedata.normalize("NFD", name.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def _identifiers(entity: Entity, published: date, reading: ArticleReading, associates: Set[str]) -> list[Identifier]:
    ids: list[Identifier] = []
    if entity.type != reading.subject_kind.value or _key(entity.name.text) != _key(reading.subject_name.value or ""):
        return ids
    ids.append(Identifier.NAME)
    if isinstance(entity, Person):
        if dob := entity.date_of_birth:
            age = published.year - dob.year - ((published.month, published.day) < (dob.month, dob.day))
            if age >= 0 and age == reading.age.value:
                ids.append(Identifier.AGE)
        if entity.city and _key(entity.city) == _key(reading.city.value or ""):
            ids.append(Identifier.CITY)
        if country(entity.nationality) and country(entity.nationality) == country(reading.nationality.value):
            ids.append(Identifier.NATIONALITY)
    linked = {_key(a) for a in associates}
    if any(_key(a.value) in linked for a in reading.named_associates):
        ids.append(Identifier.NAMED_ASSOCIATE)
    return ids


def _identified(ids: list[Identifier]) -> bool:
    # Section 7 counts city or nationality as one category.
    location = Identifier.CITY in ids or Identifier.NATIONALITY in ids
    return sum((Identifier.AGE in ids, location, Identifier.NAMED_ASSOCIATE in ids)) >= 2


def match_article(entity: Entity, article: Article, reading: ArticleReading, associates: Set[str]) -> ArticleFacts:
    """Check the reading before comparing it to trusted registry facts for this subject."""
    checked = check_article(reading, article)
    ids = _identifiers(entity, article.published, checked, associates)
    return ArticleFacts(
        article_id=article.article_id,
        subject_id=entity.entity_id,
        published=article.published,
        reading=checked,
        matched_identifiers=tuple(ids),
        relevance=Relevance.RELEVANT if _identified(ids) else Relevance.DISCOUNTED,
    )
