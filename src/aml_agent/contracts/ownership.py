"""What the Ownership agent finds (plan §3.1, §6.2; docs/contracts.md section 3.2)."""

from collections.abc import Mapping
from enum import StrEnum

from aml_agent.contracts.base import Contract, ExactFraction, Flag, Source, UntrustedText


class EffectiveOwner(Contract):
    """An owner of one entity, with its effective share and every chain that gives it (plan §3.4)."""

    owner_id: str
    pct: ExactFraction
    chains: tuple[tuple[str, ...], ...]
    sources: tuple[Source, ...]


class RelatedBasis(StrEnum):
    DIRECTOR = "director"
    OWNER = "owner"
    ADDRESS = "address"


class RelatedParty(Contract):
    """A path holder related to the customer. `disclosed` is None when the KYC profile couldn't be read."""

    entity_id: str
    basis: tuple[RelatedBasis, ...]
    disclosed: bool | None
    source_edges: tuple[Source, ...]


class DirectRelation(StrEnum):
    OWNS_CUSTOMER = "owns_customer"
    DIRECTS_CUSTOMER = "directs_customer"
    OWNED_BY_CUSTOMER = "owned_by_customer"


class DirectLink(Contract):
    """A path holder that owns, directs or is owned by the customer. Reported as a fact. What follows is policy."""

    entity_id: str
    relation: DirectRelation
    pct: ExactFraction | None
    source: Source


class PartyCheck(StrEnum):
    SCREEN = "screen"
    MEDIA = "media"


class PartyRole(StrEnum):
    PATH_ENTITY = "path_entity"
    DIRECTOR = "director"
    OWNER = "owner"


class PartyRequest(Contract):
    """A party for Screening to search. Keyed by entity ID; the name is only the search text."""

    entity_id: str
    name: UntrustedText
    name_forms: tuple[UntrustedText, ...]
    checks: tuple[PartyCheck, ...]
    role: tuple[PartyRole, ...]
    found_through: tuple[str, ...]


class KycRelation(StrEnum):
    OWNER = "owner"
    DIRECTOR = "director"
    RELATED_PARTY = "related_party"


class DifferenceKind(StrEnum):
    REGISTRY_ONLY = "registry_only"
    KYC_ONLY = "kyc_only"
    PCT_DIFFERS = "pct_differs"


class KycDifference(Contract):
    """A registry fact that differs from the KYC profile. The registry wins (POL-ALERT-2026 §3)."""

    subject_id: str
    relation: KycRelation
    kind: DifferenceKind
    kyc_pct: ExactFraction | None
    registry_pct: ExactFraction | None


class SenderType(StrEnum):
    PERSON = "person"
    COMPANY = "company"
    UNKNOWN = "unknown"


class FunnelSender(Contract):
    """A funnel sender's entity type, and whether the registry or KYC links it to the customer (OP-01).

    `related` is None when a record that could show a link couldn't be read.
    """

    entity_id: str
    type: SenderType
    related: bool | None = None


class OwnershipFindings(Contract):
    """Owners, related parties, KYC differences and the parties to check.

    `expected_activity` is None when the KYC profile couldn't be read, states none, or is dated after the review
    (OP-62). `as_of_dates` holds the source of every
    registry and KYC record read, each with its as-of date.
    """

    owners_by_entity: Mapping[str, tuple[EffectiveOwner, ...]]
    beneficial_owners: tuple[str, ...]
    related: tuple[RelatedParty, ...]
    direct_links: tuple[DirectLink, ...]
    party_requests: tuple[PartyRequest, ...]
    kyc_differences: tuple[KycDifference, ...]
    as_of_dates: tuple[Source, ...]
    expected_activity: UntrustedText | None
    funnel_senders: tuple[FunnelSender, ...]
    flags: tuple[Flag, ...] = ()
