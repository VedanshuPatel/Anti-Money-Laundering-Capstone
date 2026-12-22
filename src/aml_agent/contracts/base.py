"""Base classes and the small parts every contract uses."""

import datetime as dt
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from typing import Annotated, Any, ClassVar, Self

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator


class Contract(BaseModel):
    """Base of every contract our code builds. Immutable once built, and rejects unknown fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ModelOutput(Contract):
    """Base of every shape a model call returns. No model output has a `disposition` or `reasons` field."""


class ServiceRecord(BaseModel):
    """Base of every record the bank service returns. Immutable, and ignores fields it does not know.

    `record_id_field` names the field that identifies the record. Each field in `untrusted_fields` arrives as
    plain text and is loaded as `UntrustedText` whose `source_id` is the record's ID.
    """

    model_config = ConfigDict(frozen=True, extra="ignore")

    record_id_field: ClassVar[str | None] = None
    untrusted_fields: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="before")
    @classmethod
    def _mark_untrusted(cls, data: Any) -> Any:
        if not cls.untrusted_fields or not isinstance(data, dict) or cls.record_id_field is None:
            return data
        source_id = data.get(cls.record_id_field)
        if not isinstance(source_id, str):
            return data
        marked = dict(data)
        for name in cls.untrusted_fields:
            value = marked.get(name)
            if isinstance(value, str):
                marked[name] = {"text": value, "source_id": source_id}
            elif isinstance(value, list):
                marked[name] = [{"text": v, "source_id": source_id} if isinstance(v, str) else v for v in value]
        return marked


def _exact_fraction(value: object) -> object:
    """A JSON number arrives as a float. Read it from its written digits, not its binary value."""
    if isinstance(value, float):
        return Fraction(repr(value))
    return value


def _exact_decimal(value: object) -> object:
    if isinstance(value, float):
        return Decimal(repr(value))
    return value


ExactFraction = Annotated[Fraction, BeforeValidator(_exact_fraction)]
"""A percentage, ownership share or ratio, kept exact (plan §3.4)."""

Amount = Annotated[Decimal, BeforeValidator(_exact_decimal), Field(allow_inf_nan=False)]
"""An amount in US dollars, kept exact (plan §10.2, B-02)."""

JsonScalar = str | int | float | bool | None

SnakeCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
NonEmpty = Annotated[str, StringConstraints(min_length=1)]


class UntrustedText(Contract):
    """Text written outside our code. It enters a prompt only as a labelled data block, never as instructions."""

    text: str
    source_id: NonEmpty


class SourceSystem(StrEnum):
    LEDGER = "ledger"
    REGISTRY = "registry"
    KYC = "kyc"
    SCREENING = "screening"
    MEDIA = "media"
    DOCUMENT = "document"
    POLICY = "policy"


class Source(Contract):
    """Where a fact came from: the system, the record, the record's as-of date and when we retrieved it."""

    system: SourceSystem
    record_id: NonEmpty
    as_of: dt.date | None
    retrieved_at: AwareDatetime


class Flag(Contract):
    """A named observation for the note. Code acts only on `code`, never on free text."""

    code: SnakeCode
    subject_id: str | None = None


class DateSpan(Contract):
    """A run of whole days. Both ends are included."""

    date_from: dt.date
    date_to: dt.date

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.date_from > self.date_to:
            raise ValueError("date_from is after date_to")
        return self

    def contains(self, day: dt.date) -> bool:
        return self.date_from <= day <= self.date_to


class Stated[V](Contract):
    """A value read from a source, with the exact quote it came from. Both are None when the source doesn't say."""

    value: V | None
    quote: str | None

    @model_validator(mode="after")
    def _value_has_quote(self) -> Self:
        if (self.value is None) != (self.quote is None):
            raise ValueError("a value needs its quote, and a quote needs its value")
        return self


class Quoted[V](Contract):
    """A value read from a source, always with the exact quote it came from."""

    value: V
    quote: str
