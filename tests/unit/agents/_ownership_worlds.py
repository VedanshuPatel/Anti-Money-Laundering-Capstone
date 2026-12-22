"""Worlds for the Ownership tests: a customer, the holders its money reached, and who is behind them."""

import datetime as dt
from dataclasses import dataclass, field

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, WorldBuilder
from aml_agent.agents import ownership
from aml_agent.agents.ownership import OwnershipParameters
from aml_agent.contracts import AlertDetail, FlowFindings
from aml_agent.graph import CaseGraph
from aml_agent.policy import check_editions, parameters_in_force
from tests.unit.policy import _facts
from tests.unit.policy._config import RULINGS, TABLE, live_policies

ON_2025 = "2026-03-31"  # the last day before POL-KYC-REFRESH-2026
ON_2025_LATE = "2026-04-01"
ON_2026 = "2026-08-09"
BOTH_EDITIONS = [ON_2025, ON_2026]


def parameters_on(review_date):
    editions = check_editions(dt.date.fromisoformat(review_date), "RM-07", live_policies(), TABLE)
    return parameters_in_force(editions, TABLE, RULINGS)


@dataclass
class Case:
    """The customer CUST is wholly owned by OWN and directed by DIR, and its KYC profile says the same."""

    owners: tuple = (("OWN", 100),)
    directors: tuple = ("DIR",)
    kyc: dict | None = field(default_factory=dict)
    address: str | None = "1 Customer Road"
    world: WorldBuilder = field(default_factory=WorldBuilder)

    def __post_init__(self):
        self.people("OWN", "DIR")
        self.company("CUST", self.owners, self.directors, address=self.address)
        if self.kyc is not None:
            profile = {
                "kyc_as_of": "2025-01-15",
                "declared_owners": [("OWN", 100)],
                "declared_directors": ["DIR"],
                "expected_activity": "Wholesale of garden tools",
            }
            self.world.kyc("CUST", **(profile | self.kyc))

    def people(self, *ids):
        for entity_id in ids:
            self.world.person(f"Person {entity_id}", entity_id=entity_id)

    def company(self, entity_id, owners=(), directors=(), *, address=None):
        """A company at its own address unless one is given."""
        self.world.company(
            f"{entity_id} Ltd",
            entity_id=entity_id,
            owners=owners,
            directors=directors,
            registered_address=address or f"{entity_id} House",
            registry_as_of="2026-01-31",
        )

    def data(self):
        return self.world.build()

    async def run(self, *path, on=ON_2026, senders=(), raw_counts_met=True, bank=None, graph=None):
        """`path` is what follows the customer. `senders` are the holders who paid into its account."""
        funnel = None
        if senders:
            funnel = _facts.funnel([(n, sender, 100) for n, sender in enumerate(senders)], [], raw_counts_met)
        alert = AlertDetail.model_validate(
            {
                "alert_id": "ALR-W001",
                "customer_id": "CUST",
                "account_id": "NMB-1",
                "rule_id": "RM-07",
                "alert_date": "2026-03-01",
                "review_date": on,
                "triggered_transactions": [],
                "documents": [],
            }
        )
        return await ownership.run(
            alert,
            FlowFindings.model_validate(_facts.flow("CUST", *path, funnel=funnel)),
            OwnershipParameters.of(parameters_on(on)),
            graph if graph is not None else CaseGraph("ALR-W001"),
            bank=bank if bank is not None else FakeBankGateway(self.data()),
            clock=FakeClock(),
        )


class PatchyBank(FakeBankGateway):
    """A fake bank that can't return some records: `(method, record ID)` pairs raise the given error."""

    def __init__(self, world, error, *missing):
        super().__init__(world)
        self._error, self._missing = error, set(missing)

    async def get_entity(self, ctx, entity_id):
        self._check("get_entity", entity_id)
        return await super().get_entity(ctx, entity_id)

    async def get_relationships(self, ctx, entity_id):
        self._check("get_relationships", entity_id)
        return await super().get_relationships(ctx, entity_id)

    async def get_kyc(self, ctx, customer_id):
        self._check("get_kyc", customer_id)
        return await super().get_kyc(ctx, customer_id)

    def _check(self, method, record_id):
        if (method, record_id) in self._missing:
            raise self._error


def codes(findings):
    return [flag.code for flag in findings.flags]


def requests(findings):
    return {request.entity_id: request for request in findings.party_requests}


def bases(findings):
    return {party.entity_id: [basis.value for basis in party.basis] for party in findings.related}


def disclosed(findings, entity_id):
    return next(party.disclosed for party in findings.related if party.entity_id == entity_id)
