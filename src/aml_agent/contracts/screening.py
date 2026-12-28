"""What the Screening and media agent finds (plan §3.1, §6.3, §6.4; docs/contracts.md section 3.3)."""

from collections.abc import Mapping
from datetime import date
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, Field

from aml_agent.contracts.base import Contract, ExactFraction, Flag, ModelOutput, Quoted, Stated
from aml_agent.contracts.codes import AdverseMedia, ScreeningResult
from aml_agent.contracts.documents import Disagreement


class Attempt(Contract):
    """One search attempt, recorded before it is sent. `http_status` is None when no answer came back."""

    n: Annotated[int, Field(ge=1)]
    name_key: str
    http_status: int | None
    search_id: str | None
    at: AwareDatetime


class Identifier(StrEnum):
    NAME = "name"
    DATE_OF_BIRTH = "date_of_birth"
    NATIONALITY = "nationality"
    REGISTRATION_ID = "registration_id"
    JURISDICTION = "jurisdiction"
    ALIAS = "alias"
    AGE = "age"
    CITY = "city"
    NAMED_ASSOCIATE = "named_associate"


class IdentifierMatch(StrEnum):
    AGREE = "agree"
    DIFFER = "differ"
    MISSING = "missing"


class HitComparison(Contract):
    """A list candidate compared with the party, identifier by identifier, by code."""

    entry_id: str
    score: float
    identifiers: Mapping[Identifier, IdentifierMatch]
    confirmed: bool | None = None
    unresolved: bool = False


class PartyResult(Contract):
    """The screening of one party. A failed search is `unavailable`, never `clear`."""

    entity_id: str
    status: ScreeningResult
    attempts: tuple[Attempt, ...]
    list_version: str | None
    hits: tuple[HitComparison, ...]
    found_through: tuple[str, ...] = ()


class SubjectKind(StrEnum):
    PERSON = "person"
    COMPANY = "company"


class SubjectRole(StrEnum):
    ACCUSED = "accused"
    VICTIM = "victim"
    OTHER = "other"


class AllegationStatus(StrEnum):
    ALLEGED = "alleged"
    CHARGED = "charged"
    CONVICTED = "convicted"
    WITHDRAWN = "withdrawn"
    CLEARED = "cleared"


class OffenceKind(StrEnum):
    """The four kinds POL-SCREEN-2026 section 7 names, and everything else."""

    FINANCIAL_CRIME = "financial_crime"
    FRAUD = "fraud"
    BRIBERY = "bribery"
    SANCTIONS_EVASION = "sanctions_evasion"
    OTHER = "other"


class ArticleReading(ModelOutput):
    """What a reading call takes from one article: who it is about and what it alleges, each with its quote."""

    subject_name: Stated[str]
    subject_kind: Stated[SubjectKind]
    age: Stated[int]
    nationality: Stated[str]
    city: Stated[str]
    jurisdiction: Stated[str]
    registration_id: Stated[str]
    named_associates: tuple[Quoted[str], ...]
    allegation: Stated[str]
    subject_role: Stated[SubjectRole]
    status: Stated[AllegationStatus]
    offence: Stated[OffenceKind] = Stated[OffenceKind](value=None, quote=None)
    uncovered_charges: tuple[Quoted[str], ...] = ()


class Relevance(StrEnum):
    RELEVANT = "relevant"
    DISCOUNTED = "discounted"


class ArticleFacts(Contract):
    """An article reviewed for one subject. `reading` is None when the article couldn't be fetched or read."""

    article_id: str
    subject_id: str
    reading: ArticleReading | None
    matched_identifiers: tuple[Identifier, ...]
    relevance: Relevance
    published: date | None = None
    expected_age: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    age_match: bool | None = Field(default=None, exclude_if=lambda value: value is None)


class ScreeningFindings(Contract):
    """Every party's screening, listed holdings by entity, and the articles reviewed."""

    parties: tuple[PartyResult, ...]
    outcome: ScreeningResult
    listed_ownership_by_entity: Mapping[str, ExactFraction]
    articles: tuple[ArticleFacts, ...]
    media_outcome: AdverseMedia
    flags: tuple[Flag, ...] = ()
    disagreements: tuple[Disagreement, ...] = ()
