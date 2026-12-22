"""Records the bank service returns (docs/API.md), and the list responses the gateway builds from them.

Identity fields and the lists whose absence would be a guess are required. Descriptive fields are optional, so a
record that lacks one still loads and the gap stays visible. A missing or unreadable required field raises
`RecordInvalid` for that record only (plan §10.2, B-01).
"""

import datetime as dt
from collections.abc import Sequence
from enum import StrEnum
from fractions import Fraction
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field, StrictBool, TypeAdapter, ValidationError, model_validator

from aml_agent.contracts.base import Amount, Contract, ExactFraction, ServiceRecord, UntrustedText
from aml_agent.contracts.errors import RecordInvalid


class InvalidRecord(Contract):
    """A record in a list response that could not be loaded. `fields` names what was missing or unreadable."""

    record_type: str
    record_id: str | None
    fields: tuple[str, ...]


# ---------- alerts and documents ----------
class AlertSummary(ServiceRecord):
    """One row of the alert queue."""

    record_id_field = "alert_id"

    alert_id: str
    customer_id: str
    account_id: str
    rule_id: str
    alert_date: dt.date
    review_date: dt.date


class AlertDetail(AlertSummary):
    """An alert with its narrative, triggering transactions (the last is the debit to trace) and documents."""

    untrusted_fields = ("narrative",)

    narrative: UntrustedText | None = None
    triggered_transactions: tuple[str, ...]
    documents: tuple[str, ...]


class AlertQueue(Contract):
    alerts: tuple[AlertSummary, ...]
    invalid: tuple[InvalidRecord, ...] = ()


class Document(ServiceRecord):
    record_id_field = "doc_id"
    untrusted_fields = ("text",)

    doc_id: str
    text: UntrustedText


# ---------- ledger ----------
def _date_part(value: object) -> object:
    """A ledger date may arrive as a timestamp. Rules work in whole dates, so keep the date as written (B-02)."""
    if isinstance(value, str) and len(value) > len("YYYY-MM-DD"):
        try:
            return dt.datetime.fromisoformat(value).date()
        except ValueError:
            return value
    return value


class Transaction(ServiceRecord):
    record_id_field = "tx_id"
    untrusted_fields = ("reference",)

    tx_id: str
    date: Annotated[dt.date, BeforeValidator(_date_part)]
    from_account: str
    to_account: str
    amount_usd: Amount
    reference: UntrustedText | None = None


class Account(ServiceRecord):
    record_id_field = "account_id"

    account_id: str
    holder_id: str
    in_bank: StrictBool
    bank: str | None = None


class AccountLedger(Contract):
    account_id: str
    transactions: tuple[Transaction, ...]
    invalid: tuple[InvalidRecord, ...] = ()


# ---------- registry and KYC ----------
class Company(ServiceRecord):
    record_id_field = "entity_id"
    untrusted_fields = ("name", "registered_address", "activity")

    entity_id: str
    type: Literal["company"]
    name: UntrustedText
    jurisdiction: str | None = None
    registration_id: str | None = None
    registered_address: UntrustedText | None = None
    activity: UntrustedText | None = None
    incorporated: dt.date | None = None
    registry_as_of: dt.date | None = None


class Person(ServiceRecord):
    record_id_field = "entity_id"
    untrusted_fields = ("name",)

    entity_id: str
    type: Literal["person"]
    name: UntrustedText
    date_of_birth: dt.date | None = None
    nationality: str | None = None
    city: str | None = None


Entity = Annotated[Company | Person, Field(discriminator="type")]


class OwnerLink(ServiceRecord):
    """A direct owner and its percentage. Effective ownership is ours to compute (docs/API.md)."""

    owner_id: str
    pct: ExactFraction


class Holding(ServiceRecord):
    entity_id: str
    pct: ExactFraction


_SHARE: TypeAdapter[Fraction] = TypeAdapter(ExactFraction)


def _is_share(value: object) -> bool:
    """Whether a value reads as a percentage from 0 to 100."""
    try:
        return 0 <= _SHARE.validate_python(value) <= 100
    except ValidationError:
        return False


class Relationships(ServiceRecord):
    """An entity's direct links. `owners_without_pct` names each owner whose percentage is missing or unreadable.

    Such an owner is still known, so it doesn't make the record invalid (O-05). Its share is never guessed.
    """

    record_id_field = "entity_id"

    entity_id: str
    registry_as_of: dt.date | None = None
    owners: tuple[OwnerLink, ...]
    directors: tuple[str, ...]
    owns: tuple[Holding, ...] = ()
    directorships: tuple[str, ...] = ()
    owners_without_pct: tuple[str, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _set_apart_owners_without_pct(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not isinstance(data.get("owners"), list):
            return data
        kept, without = [], list(data.get("owners_without_pct") or ())
        for row in data["owners"]:
            if isinstance(row, dict) and isinstance(row.get("owner_id"), str) and not _is_share(row.get("pct")):
                without.append(row["owner_id"])
            else:
                kept.append(row)
        return {**data, "owners": kept, "owners_without_pct": without}


class AccountSummary(ServiceRecord):
    record_id_field = "account_id"

    account_id: str
    bank: str | None = None
    in_bank: StrictBool


class EntityAccounts(Contract):
    entity_id: str
    accounts: tuple[AccountSummary, ...]
    invalid: tuple[InvalidRecord, ...] = ()


class EntitySearch(Contract):
    results: tuple[Entity, ...]
    truncated: bool
    invalid: tuple[InvalidRecord, ...] = ()


class DeclaredOwner(ServiceRecord):
    person_id: str
    pct: ExactFraction


class KycProfile(ServiceRecord):
    """The customer's KYC profile as recorded at onboarding. The declared lists are required: absent is not empty."""

    record_id_field = "customer_id"
    untrusted_fields = ("legal_name", "expected_activity")

    customer_id: str
    legal_name: UntrustedText | None = None
    kyc_as_of: dt.date
    declared_owners: tuple[DeclaredOwner, ...]
    declared_directors: tuple[str, ...]
    declared_related_parties: tuple[str, ...]
    expected_activity: UntrustedText | None = None
    expected_monthly_credits_usd: Amount | None = None


# ---------- screening and news ----------
class EntityType(StrEnum):
    PERSON = "person"
    COMPANY = "company"


class ScreeningHit(ServiceRecord):
    """A candidate from the restricted-parties list, not a match. Missing identifiers stay None (Q9)."""

    record_id_field = "entry_id"
    untrusted_fields = ("name", "aliases")

    entry_id: str
    type: EntityType
    name: UntrustedText
    aliases: tuple[UntrustedText, ...] = ()
    date_of_birth: dt.date | None = None
    nationality: str | None = None
    registration_id: str | None = None
    jurisdiction: str | None = None
    program: str | None = None
    listed_on: dt.date | None = None
    score: float


class ScreeningSearch(Contract):
    search_id: str
    searched_name: str
    list_version: str
    threshold: float
    hits: tuple[ScreeningHit, ...]
    invalid: tuple[InvalidRecord, ...] = ()


class MediaHit(ServiceRecord):
    record_id_field = "article_id"
    untrusted_fields = ("headline",)

    article_id: str
    headline: UntrustedText
    published: dt.date
    source: str | None = None


class MediaSearch(Contract):
    query: str
    results: tuple[MediaHit, ...]
    invalid: tuple[InvalidRecord, ...] = ()


class Article(ServiceRecord):
    record_id_field = "article_id"
    untrusted_fields = ("headline", "text")

    article_id: str
    headline: UntrustedText
    published: dt.date
    source: str | None = None
    text: UntrustedText


# ---------- policies ----------
class PolicySummary(ServiceRecord):
    record_id_field = "policy_id"

    policy_id: str
    title: str


class PolicyList(Contract):
    policies: tuple[PolicySummary, ...]
    invalid: tuple[InvalidRecord, ...] = ()


class Policy(ServiceRecord):
    """Policy text. It is data in a prompt like any other text from the service (plan §9.1)."""

    record_id_field = "policy_id"
    untrusted_fields = ("text",)

    policy_id: str
    text: UntrustedText


# ---------- review queue and health ----------
class ReviewReceipt(ServiceRecord):
    record_id_field = "review_id"

    review_id: str
    status: str
    draft_hash: str


class Review(ServiceRecord):
    """A review read back from the queue. The service names its columns `id` and `hash`."""

    review_id: str
    alert_id: str
    draft: str
    draft_hash: str
    status: str
    reviewer: str | None = None
    created_at: dt.datetime
    decided_at: dt.datetime | None = None

    @model_validator(mode="before")
    @classmethod
    def _service_column_names(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        renamed = dict(data)
        for column, field in (("id", "review_id"), ("hash", "draft_hash")):
            if column in renamed and field not in renamed:
                renamed[field] = renamed.pop(column)
        return renamed


class Health(ServiceRecord):
    status: str
    dataset: str | None = None


# ---------- loading ----------
def _record_id(record_type: type[ServiceRecord], data: object) -> str | None:
    if record_type.record_id_field is None or not isinstance(data, dict):
        return None
    value = data.get(record_type.record_id_field)
    return value if isinstance(value, str) else None


def _bad_fields(error: ValidationError) -> tuple[str, ...]:
    return tuple(sorted({str(item["loc"][0]) for item in error.errors() if item["loc"]}))


def load_record[R: ServiceRecord](record_type: type[R], data: object) -> R:
    """Load one record. Unknown fields are ignored. A missing or unreadable required field raises RecordInvalid."""
    try:
        return record_type.model_validate(data)
    except ValidationError as error:
        raise RecordInvalid(record_type.__name__, _record_id(record_type, data), _bad_fields(error)) from error


def load_records[R: ServiceRecord](
    record_type: type[R], items: object
) -> tuple[tuple[R, ...], tuple[InvalidRecord, ...]]:
    """Load each record of a list on its own. Returns the valid records and a note of each invalid one."""
    if not isinstance(items, Sequence) or isinstance(items, str):
        raise RecordInvalid(record_type.__name__, None, ())
    valid: list[R] = []
    invalid: list[InvalidRecord] = []
    for item in items:
        try:
            valid.append(load_record(record_type, item))
        except RecordInvalid as error:
            invalid.append(InvalidRecord(record_type=error.record_type, record_id=error.record_id, fields=error.fields))
    return tuple(valid), tuple(invalid)


def load_entity(data: object) -> Company | Person:
    """Load an entity as a Company or a Person by its `type`. Any other type is never guessed."""
    kind = data.get("type") if isinstance(data, dict) else None
    if kind == "company":
        return load_record(Company, data)
    if kind == "person":
        return load_record(Person, data)
    raise RecordInvalid("Entity", _record_id(Person, data), ("type",))
