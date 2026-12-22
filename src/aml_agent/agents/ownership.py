"""The Ownership agent: who is behind each path holder, and how each is linked to the customer (docs/contracts.md §3.2).

It calls no model. It reads every record first, then works from the case graph alone. What it could not read is named
in a flag, and what that means for the alert is left to the policy engine.
"""

import datetime as dt
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal

from aml_agent.agents._registry import RegistryReader
from aml_agent.contracts import (
    AlertDetail,
    BankError,
    CallContext,
    Company,
    DifferenceKind,
    DirectLink,
    DirectRelation,
    EffectiveOwner,
    Flag,
    FlowFindings,
    FunnelSender,
    KycDifference,
    KycProfile,
    KycRelation,
    OwnershipFindings,
    PartyCheck,
    PartyRequest,
    PartyRole,
    Person,
    RelatedBasis,
    RelatedParty,
    SenderType,
    Source,
    UntrustedText,
)
from aml_agent.graph import CaseGraph, Owners, Stake, address_key, owners_of
from aml_agent.policy import Parameters
from aml_agent.policy.rules import numbers
from aml_agent.policy.settings_table import Alert2025Parameters, Screen2026Parameters
from aml_agent.ports import BankGateway, Clock

COMPONENT = "ownership"

_SCREEN = (PartyCheck.SCREEN,)
_SCREEN_AND_MEDIA = (PartyCheck.SCREEN, PartyCheck.MEDIA)


# ---------- parameters ----------
@dataclass(frozen=True)
class OwnershipParameters:
    """The numbers and rule choices of the editions in force.

    `owner_share` is which share must reach `related_owner_min_pct`: the effective share of a person (2026 §3), or
    the direct share of a person or a company (2025 §3, OP-07). Under 2025 §3 a party on any list of the KYC profile
    is disclosed, and under 2026 §3 only a declared related party is. A profile dated after the review decides
    nothing unless the review is before `late_kyc_until` (OP-08, OP-62).
    """

    related_owner_min_pct: Fraction
    owner_share: Literal["direct", "effective"]
    any_kyc_list_discloses: bool
    late_kyc_until: dt.date | None
    screened_owner_min_pct: Fraction
    beneficial_owner_min_pct: Fraction

    @classmethod
    def of(cls, parameters: Parameters) -> "OwnershipParameters":
        """Ownership's share of the parameters in force."""
        is_2025, rulings = isinstance(parameters.alert, Alert2025Parameters), parameters.rulings.related
        screening = numbers(parameters.screening, Screen2026Parameters)
        return cls(
            related_owner_min_pct=parameters.alert.related_owner_min_pct,
            owner_share=rulings.shared_owner_2025.value if is_2025 else "effective",
            any_kyc_list_discloses=is_2025,
            late_kyc_until=rulings.late_kyc_2025_until.value if is_2025 else None,
            screened_owner_min_pct=screening.screened_owner_min_pct,
            beneficial_owner_min_pct=screening.beneficial_owner_min_pct,
        )


# ---------- the agent ----------
async def run(
    alert: AlertDetail,
    flow: FlowFindings,
    parameters: OwnershipParameters,
    graph: CaseGraph,
    *,
    bank: BankGateway,
    clock: Clock,
) -> OwnershipFindings:
    """Read the records behind the path holders, the customer and the funnel senders, then compare them."""
    records = _Records(RegistryReader(bank, clock, graph, CallContext(alert_id=alert.alert_id, component=COMPONENT)))
    holders = tuple(dict.fromkeys((alert.customer_id, *flow.path)))
    funnel = flow.funnel if flow.funnel is not None and flow.funnel.raw_counts_met else None
    senders = tuple(dict.fromkeys(c.sender_id for c in funnel.credits if c.sender_id)) if funnel is not None else ()
    await records.read(alert.customer_id, holders, senders)
    return _Case(alert, holders, parameters, graph, records).findings(last_holder=flow.path[-1], senders=senders)


# ---------- reading ----------
class _Records:
    """Asks for every record the findings need, each once, and notes what was read and what could not be."""

    def __init__(self, reader: RegistryReader) -> None:
        self._reader = reader
        self._is_person: dict[str, bool | None] = {}
        self._visited: set[str] = set()
        self._directors: dict[str, tuple[str, ...]] = {}
        self.flags: list[Flag] = []

    @property
    def read_entities(self) -> list[str]:
        return [entity_id for entity_id, is_person in self._is_person.items() if is_person is not None]

    @property
    def read_relationships(self) -> list[str]:
        return list(self._directors)

    async def read(self, customer_id: str, holders: Iterable[str], senders: Iterable[str]) -> None:
        try:
            await self._reader.kyc(customer_id)
        except BankError:
            self.flags.append(Flag(code="kyc_unreadable", subject_id=customer_id))
        for holder_id in holders:
            await self._upward(holder_id)
            if holder_id != customer_id:
                for director_id in self._directors.get(holder_id, ()):
                    await self._entity(director_id, "entity_unreadable")
        for sender_id in senders:
            await self._entity(sender_id, "funnel_sender_unreadable")

    async def _entity(self, entity_id: str, code: str) -> bool | None:
        """Read an entity record. Returns whether it is a person, or None and a flag when it can't be read."""
        if entity_id not in self._is_person:
            try:
                self._is_person[entity_id] = isinstance(await self._reader.entity(entity_id), Person)
            except BankError:
                self._is_person[entity_id] = None
        if self._is_person[entity_id] is None:
            self.flags.append(Flag(code=code, subject_id=entity_id))
        return self._is_person[entity_id]

    async def _upward(self, holder_id: str) -> None:
        """Read a holder and everyone above it, visiting each once, so circular ownership ends.

        An entity whose own record can't be read may still have owners and directors, so those are asked for.
        """
        waiting = [holder_id]
        while waiting:
            entity_id = waiting.pop(0)
            if entity_id in self._visited:
                continue
            self._visited.add(entity_id)
            if await self._entity(entity_id, "entity_unreadable"):
                continue
            try:
                relationships = await self._reader.relationships(entity_id)
            except BankError:
                self.flags.append(Flag(code="relationships_unreadable", subject_id=entity_id))
                continue
            self._directors[entity_id] = relationships.directors
            waiting += [link.owner_id for link in relationships.owners]
            waiting += relationships.owners_without_pct


# ---------- comparing ----------
@dataclass
class _Asked:
    """What is known so far of one party to check."""

    roles: dict[PartyRole, None] = field(default_factory=dict)
    checks: dict[PartyCheck, None] = field(default_factory=dict)
    through: dict[str, None] = field(default_factory=dict)


class _Case:
    """One alert's findings, worked out from the case graph with every record already read."""

    def __init__(
        self,
        alert: AlertDetail,
        holders: tuple[str, ...],
        parameters: OwnershipParameters,
        graph: CaseGraph,
        records: _Records,
    ) -> None:
        self._review_date = alert.review_date
        self._customer = alert.customer_id
        self._others = holders[1:]
        self._parameters = parameters
        self._graph = graph
        self._records = records
        self._kyc = graph.kyc(alert.customer_id)
        self._owners: dict[str, Owners] = {holder: owners_of(graph, holder) for holder in holders}

    def findings(self, *, last_holder: str, senders: tuple[str, ...]) -> OwnershipFindings:
        related = self._related()
        return OwnershipFindings(
            owners_by_entity={holder: self._people(holder) for holder in self._owners if not self._is_person(holder)},
            beneficial_owners=tuple(
                owner.owner_id
                for owner in self._people(last_holder)
                if owner.pct >= self._parameters.beneficial_owner_min_pct
            ),
            related=related,
            direct_links=tuple(link for holder in self._others for link in self._links(holder)),
            party_requests=self._party_requests(),
            kyc_differences=self._kyc_differences({party.entity_id for party in related}),
            as_of_dates=self._sources(),
            expected_activity=self._kyc.expected_activity if self._kyc is not None and self._kyc_decides() else None,
            funnel_senders=tuple(self._sender(sender_id) for sender_id in senders),
            flags=tuple(dict.fromkeys((*self._records.flags, *self._flags()))),
        )

    # ---------- small lookups ----------
    def _is_person(self, entity_id: str) -> bool:
        return isinstance(self._graph.entity_record(entity_id), Person)

    def _is_company(self, entity_id: str) -> bool:
        return isinstance(self._graph.entity_record(entity_id), Company)

    def _directors(self, entity_id: str) -> tuple[str, ...]:
        relationships = self._graph.relationships(entity_id)
        return relationships.directors if relationships is not None else ()

    def _people(self, holder: str) -> tuple[EffectiveOwner, ...]:
        """The persons with a known share of a holder. A holding company is never listed beside those behind it."""
        return tuple(
            EffectiveOwner(owner_id=stake.owner_id, pct=stake.pct, chains=stake.chains, sources=stake.sources)
            for stake in self._owners[holder].stakes.values()
            if stake.chains and self._is_person(stake.owner_id)
        )

    # ---------- related parties ----------
    def _shares(self, holder: str) -> dict[str, Fraction]:
        """The shares that count toward a shared owner in the edition in force."""
        if self._parameters.owner_share == "effective":
            return {owner.owner_id: owner.pct for owner in self._people(holder)}
        relationships = self._graph.relationships(holder)
        shares: dict[str, Fraction] = {}
        for link in relationships.owners if relationships is not None else ():
            shares[link.owner_id] = shares.get(link.owner_id, Fraction()) + link.pct
        return shares

    def _large_owners(self, holder: str) -> set[str]:
        return {key for key, pct in self._shares(holder).items() if pct >= self._parameters.related_owner_min_pct}

    def _address(self, entity_id: str) -> str | None:
        """The key of a company's registered address, or None when the registry gives none."""
        entity = self._graph.entity_record(entity_id)
        address = entity.registered_address if isinstance(entity, Company) else None
        return address_key(address.text) or None if address is not None else None

    def _related(self) -> tuple[RelatedParty, ...]:
        """Each path holder that meets a test of §3, or owns or directs the customer (client, Q7), on every basis."""
        customer, found = self._customer, []
        for holder in self._others:
            person = {holder} if not self._is_company(holder) else set()
            basis: list[RelatedBasis] = []
            edges: list[Source] = []
            if set(self._directors(customer)) & ({*self._directors(holder)} | person):
                basis.append(RelatedBasis.DIRECTOR)
                edges += self._relationship_sources(customer, holder)
            if shared := self._large_owners(customer) & (self._large_owners(holder) | person):
                basis.append(RelatedBasis.OWNER)
                edges += self._relationship_sources(customer, holder)
                edges += [
                    source
                    for entity_id in (customer, holder)
                    for owner_id in shared
                    if owner_id in self._owners[entity_id].stakes
                    for source in self._owners[entity_id].stakes[owner_id].sources
                ]
            address = self._address(customer)
            if address is not None and address == self._address(holder):
                basis.append(RelatedBasis.ADDRESS)
                edges += [self._graph.record_source(entity_id, "entity") for entity_id in (customer, holder)]
            if basis:
                found.append(
                    RelatedParty(
                        entity_id=holder,
                        basis=tuple(basis),
                        disclosed=self._disclosed(holder),
                        source_edges=tuple(dict.fromkeys(edges)),
                    )
                )
        return tuple(found)

    def _relationship_sources(self, *entity_ids: str) -> list[Source]:
        return [
            self._graph.record_source(entity_id, "relationships")
            for entity_id in entity_ids
            if self._graph.relationships(entity_id) is not None
        ]

    def _disclosed(self, holder: str) -> bool | None:
        """Whether the KYC profile discloses the relationship, or None when the profile couldn't be read."""
        if self._kyc is None:
            return None
        if not self._kyc_decides():
            return False
        listed = set(self._kyc.declared_related_parties)
        if self._parameters.any_kyc_list_discloses:
            listed |= _declared_people(self._kyc)
        return holder in listed

    def _kyc_is_late(self) -> bool:
        return self._kyc is not None and self._kyc.kyc_as_of > self._review_date

    def _kyc_decides(self) -> bool:
        """Whether what the profile says may affect this alert.

        `POL-KYC-REFRESH-2026`: a refresh "does not decide the alert under investigation".
        """
        until = self._parameters.late_kyc_until
        return not self._kyc_is_late() or (until is not None and self._review_date < until)

    def _links(self, holder: str) -> list[DirectLink]:
        """The holder's own ownership or directorship of the customer, and the customer's stake in it, at any size."""
        customer, links = self._customer, []
        owns = self._owners[customer].stakes.get(holder)
        owned = self._owners[holder].stakes.get(customer)
        for relation, stake in ((DirectRelation.OWNS_CUSTOMER, owns), (DirectRelation.OWNED_BY_CUSTOMER, owned)):
            if stake is not None:
                pct = None if stake.open_chains else stake.pct
                links.append(DirectLink(entity_id=holder, relation=relation, pct=pct, source=stake.sources[0]))
        if holder in self._directors(customer):
            source = self._graph.record_source(customer, "relationships")
            relation = DirectRelation.DIRECTS_CUSTOMER
            links.append(DirectLink(entity_id=holder, relation=relation, pct=None, source=source))
        return links

    # ---------- the parties to check ----------
    def _party_requests(self) -> tuple[PartyRequest, ...]:
        """Every path entity but the customer, its directors, and its owners from 10 percent (`POL-SCREEN-2026` §1, §7).

        `found_through` names each path entity a person directs or owns, and each holding company on the way.
        """
        asked: dict[str, _Asked] = {}

        def ask(entity_id: str, role: PartyRole, checks: Iterable[PartyCheck], through: Iterable[str]) -> None:
            party = asked.setdefault(entity_id, _Asked())
            party.roles[role] = None
            party.checks |= dict.fromkeys(checks)
            party.through |= dict.fromkeys(through)

        for holder in self._others:
            ask(holder, PartyRole.PATH_ENTITY, _SCREEN_AND_MEDIA, ())
            for director_id in self._directors(holder):
                ask(director_id, PartyRole.DIRECTOR, _SCREEN_AND_MEDIA, (holder,))
            for stake in self._owners[holder].stakes.values():
                if checks := self._owner_checks(stake):
                    behind = [key for chain in (*stake.chains, *stake.open_chains) for key in chain[:-1]]
                    ask(stake.owner_id, PartyRole.OWNER, checks, (holder, *behind))
        return tuple(
            PartyRequest(
                entity_id=entity_id,
                name=self._name(entity_id),
                name_forms=(),
                checks=tuple(check for check in PartyCheck if check in party.checks),
                role=tuple(party.roles),
                found_through=tuple(party.through),
            )
            for entity_id, party in asked.items()
        )

    def _owner_checks(self, stake: Stake) -> tuple[PartyCheck, ...]:
        """The checks an owner needs. One whose share isn't stated may hold any share, so it gets both (O-05)."""
        if self._is_company(stake.owner_id):
            return ()
        if stake.open_chains or stake.pct >= self._parameters.beneficial_owner_min_pct:
            return _SCREEN_AND_MEDIA
        return _SCREEN if stake.pct >= self._parameters.screened_owner_min_pct else ()

    def _name(self, entity_id: str) -> UntrustedText:
        """The registry name. For a party whose record is unread, the ID stands in.

        Screening never searches it, because it has no registry record, and reports the party as unavailable.
        """
        entity = self._graph.entity_record(entity_id)
        return entity.name if entity is not None else UntrustedText(text=entity_id, source_id=entity_id)

    # ---------- the KYC profile against the registry ----------
    def _kyc_differences(self, related: Collection[str]) -> tuple[KycDifference, ...]:
        """Where the profile and the registry disagree. A fact the registry could not give is not a difference."""
        kyc = self._kyc
        if kyc is None or self._graph.relationships(self._customer) is None:
            return ()
        return (
            *self._owner_differences(kyc),
            *_list_differences(KycRelation.DIRECTOR, self._directors(self._customer), kyc.declared_directors),
            *self._related_differences(kyc, related),
        )

    def _owner_differences(self, kyc: KycProfile) -> list[KycDifference]:
        registry = {owner.owner_id: owner.pct for owner in self._people(self._customer)}
        declared: dict[str, Fraction] = {}
        for owner in kyc.declared_owners:
            declared[owner.person_id] = declared.get(owner.person_id, Fraction()) + owner.pct
        stakes, complete = self._owners[self._customer].stakes, self._ownership_is_read()
        differences = []
        for person_id in dict.fromkeys((*registry, *declared)):
            if person_id in stakes and stakes[person_id].open_chains:
                continue
            in_registry, in_kyc = registry.get(person_id), declared.get(person_id)
            if in_registry == in_kyc or (in_registry is None and not complete):
                continue
            kind = DifferenceKind.PCT_DIFFERS
            if in_registry is None or in_kyc is None:
                kind = DifferenceKind.KYC_ONLY if in_registry is None else DifferenceKind.REGISTRY_ONLY
            differences.append(_difference(person_id, KycRelation.OWNER, kind, in_kyc, in_registry))
        return differences

    def _related_differences(self, kyc: KycProfile, related: Collection[str]) -> list[KycDifference]:
        """Path holders only. A related party the profile already lists as an owner or director is no difference."""
        declared = set(kyc.declared_related_parties)
        registry_only = [
            _difference(holder, KycRelation.RELATED_PARTY, DifferenceKind.REGISTRY_ONLY)
            for holder in self._others
            if holder in related and holder not in declared | _declared_people(kyc)
        ]
        kyc_only = [
            _difference(holder, KycRelation.RELATED_PARTY, DifferenceKind.KYC_ONLY)
            for holder in self._others
            if holder in declared and holder not in related
        ]
        return registry_only + kyc_only

    def _ownership_is_read(self) -> bool:
        """Whether every owner above the customer is known: a person, or a company whose owners were read."""
        above = (self._customer, *self._owners[self._customer].stakes)
        return all(self._is_person(key) or self._graph.relationships(key) is not None for key in above)

    # ---------- funnel senders ----------
    def _sender(self, sender_id: str) -> FunnelSender:
        entity = self._graph.entity_record(sender_id)
        kind = SenderType.UNKNOWN
        if entity is not None:
            kind = SenderType.PERSON if isinstance(entity, Person) else SenderType.COMPANY
        return FunnelSender(entity_id=sender_id, type=kind, related=self._sender_is_related(sender_id))

    def _sender_is_related(self, sender_id: str) -> bool | None:
        """Whether the registry or KYC links a sender to the customer (OP-01), or None when an unread record might.

        A link that only a profile dated after the review shows does not count (OP-62).
        """
        kyc, needed = self._kyc, self._parameters.related_owner_min_pct
        stake = self._owners[self._customer].stakes.get(sender_id)
        if sender_id in (self._customer, *self._directors(self._customer)) or (stake and stake.pct >= needed):
            return True
        if kyc is not None and self._kyc_decides():
            declared = sum((o.pct for o in kyc.declared_owners if o.person_id == sender_id), Fraction())
            if declared >= needed or sender_id in (*kyc.declared_directors, *kyc.declared_related_parties):
                return True
        known = kyc is not None and self._ownership_is_read() and not (stake and stake.open_chains)
        return False if known else None

    # ---------- flags and sources ----------
    def _flags(self) -> list[Flag]:
        flags = []
        for company_id in self._records.read_relationships:
            relationships = self._graph.relationships(company_id)
            if relationships is None or not self._is_company(company_id):
                continue
            if relationships.owners_without_pct:
                flags.append(Flag(code="owner_share_missing", subject_id=company_id))
            elif sum((link.pct for link in relationships.owners), Fraction()) != 100:
                flags.append(Flag(code="owner_shares_not_100", subject_id=company_id))
        for holder, owners in self._owners.items():
            flags += [Flag(code="circular_ownership", subject_id=company_id) for company_id in owners.cycles]
            if self._is_company(holder) and self._address(holder) is None:
                flags.append(Flag(code="registered_address_missing", subject_id=holder))
        if self._kyc_is_late():
            flags.append(Flag(code="kyc_dated_after_review", subject_id=self._customer))
        if self._kyc is not None and self._kyc.expected_activity is None:
            flags.append(Flag(code="expected_activity_missing", subject_id=self._customer))
        return flags

    def _sources(self) -> tuple[Source, ...]:
        """The source of every record read, one for each record and as-of date."""
        sources = [self._graph.record_source(self._customer, "kyc")] if self._kyc is not None else []
        sources += [self._graph.record_source(key, "entity") for key in self._records.read_entities]
        sources += self._relationship_sources(*self._records.read_relationships)
        return tuple({(source.system, source.record_id, source.as_of): source for source in sources}.values())


def _declared_people(kyc: KycProfile) -> set[str]:
    """The owners and directors the profile lists."""
    return {*kyc.declared_directors, *(owner.person_id for owner in kyc.declared_owners)}


def _difference(
    subject_id: str,
    relation: KycRelation,
    kind: DifferenceKind,
    kyc_pct: Fraction | None = None,
    registry_pct: Fraction | None = None,
) -> KycDifference:
    return KycDifference(
        subject_id=subject_id, relation=relation, kind=kind, kyc_pct=kyc_pct, registry_pct=registry_pct
    )


def _list_differences(relation: KycRelation, registry: Iterable[str], declared: Iterable[str]) -> list[KycDifference]:
    in_registry, in_kyc = dict.fromkeys(registry), dict.fromkeys(declared)
    return [
        *(_difference(key, relation, DifferenceKind.REGISTRY_ONLY) for key in in_registry if key not in in_kyc),
        *(_difference(key, relation, DifferenceKind.KYC_ONLY) for key in in_kyc if key not in in_registry),
    ]
