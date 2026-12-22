"""Reads registry and KYC records through the case graph: each is fetched the first time it is needed (plan §3.4)."""

import datetime as dt

from aml_agent.contracts import CallContext, Company, Entity, KycProfile, Relationships, Source, SourceSystem
from aml_agent.graph import CaseGraph, Provenance
from aml_agent.ports import BankGateway, Clock


class RegistryReader:
    """Answers from the graph when it can. Otherwise it asks the bank and adds the record with its provenance.

    A read that fails raises the gateway's `BankError` and adds nothing.
    """

    def __init__(self, bank: BankGateway, clock: Clock, graph: CaseGraph, ctx: CallContext) -> None:
        self._bank = bank
        self._clock = clock
        self._graph = graph
        self._ctx = ctx

    def _provenance(self, system: SourceSystem, record_id: str, as_of: dt.date | None, endpoint: str) -> Provenance:
        source = Source(system=system, record_id=record_id, as_of=as_of, retrieved_at=self._clock.now())
        return Provenance(source=source, endpoint=endpoint, asked_by=self._ctx.component)

    async def entity(self, entity_id: str) -> Entity:
        known = self._graph.entity_record(entity_id)
        if known is not None:
            return known
        entity = await self._bank.get_entity(self._ctx, entity_id)
        as_of = entity.registry_as_of if isinstance(entity, Company) else None
        endpoint = "/v1/entities/{entity_id}"
        self._graph.add_entity(entity, self._provenance(SourceSystem.REGISTRY, entity_id, as_of, endpoint))
        return entity

    async def relationships(self, entity_id: str) -> Relationships:
        known = self._graph.relationships(entity_id)
        if known is not None:
            return known
        found = await self._bank.get_relationships(self._ctx, entity_id)
        endpoint = "/v1/entities/{entity_id}/relationships"
        provenance = self._provenance(SourceSystem.REGISTRY, entity_id, found.registry_as_of, endpoint)
        self._graph.add_relationships(found, provenance)
        return found

    async def kyc(self, customer_id: str) -> KycProfile:
        known = self._graph.kyc(customer_id)
        if known is not None:
            return known
        profile = await self._bank.get_kyc(self._ctx, customer_id)
        provenance = self._provenance(SourceSystem.KYC, customer_id, profile.kyc_as_of, "/v1/kyc/{customer_id}")
        self._graph.add_kyc(profile, provenance)
        return profile
