"""Worlds and settings for the Flow tests. Fixture IDs are those of plan section 10.2."""

import datetime as dt
from dataclasses import dataclass, field
from fractions import Fraction

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, WorldBuilder
from aml_agent.agents import flow
from aml_agent.contracts import CallContext
from aml_agent.graph import CaseGraph

CTX = CallContext(alert_id="test", component="test")

# The numbers of POL-ALERT-2026 sections 2 and 5, and the client's 30-day lookback (Q12).
TRACE = flow.TraceParameters(window_days=5, min_pct=Fraction(85), max_pct=Fraction(100))
FUNNEL = flow.FunnelParameters(min_credits=8, min_senders=6, span_days=10, lookback_days=30, outflow_days=3)
EDITION_2026 = flow.FlowParameters(trace=TRACE, funnel=FUNNEL)
EDITION_2025 = flow.FlowParameters(trace=TRACE, funnel=None)

PAID = dt.date(2026, 7, 10)
ALERTED = dt.date(2026, 7, 30)


def day(offset):
    """A date counted from the day the customer paid."""
    return PAID + dt.timedelta(days=offset)


@dataclass
class Case:
    """A customer who pays 1,000 into an account, and what happens next. Every ID is chosen by the test."""

    world: WorldBuilder = field(default_factory=WorldBuilder)

    def __post_init__(self):
        self.holder("CUST")
        self.account("CUST", "NMB-C")

    def holder(self, entity_id):
        self.world.company(f"{entity_id} Ltd", entity_id=entity_id)

    def account(self, holder_id, account_id):
        self.world.account(holder_id, in_bank=account_id.startswith("NMB-"), account_id=account_id)

    def parties(self, *account_ids):
        """One new holder per account: NMB-X is held by X."""
        for account_id in account_ids:
            holder_id = account_id.split("-", 1)[1]
            self.holder(holder_id)
            self.account(holder_id, account_id)

    def pay(self, tx_id, from_account, to_account, amount=1000, offset=0):
        self.world.transaction(from_account, to_account, amount, day(offset), tx_id=tx_id)

    def alert(self, *triggered, alert_date=ALERTED):
        self.world.alert(
            customer_id="CUST",
            account_id="NMB-C",
            triggered=triggered or ("TX-1",),
            alert_date=alert_date,
            review_date="2026-08-09",
            alert_id="ALR-W001",
        )

    def gateway(self):
        if not self.world.build()["alerts"]:
            self.alert()
        return FakeBankGateway(self.world.build())

    async def run(self, parameters=EDITION_2025, *, bank=None, graph=None):
        bank = bank if bank is not None else self.gateway()
        alert = await bank.get_alert(CTX, "ALR-W001")
        bank.calls.clear()
        graph = graph if graph is not None else CaseGraph(alert.alert_id)
        return await flow.run(alert, parameters, graph, bank=bank, clock=FakeClock())


def two_hop_case(amount=1000, offset=0):
    """The customer pays 1,000 to X at Northmarsh, and X sends `amount` to Y elsewhere `offset` days later."""
    case = Case()
    case.parties("NMB-X", "EXT-Y")
    case.pay("TX-1", "NMB-C", "NMB-X")
    case.pay("TX-2", "NMB-X", "EXT-Y", amount, offset)
    return case


def funnel_case(offsets, senders=6):
    """One credit of 100 per offset into the customer's account, from `senders` people in turn, then one debit."""
    case = Case()
    case.parties("EXT-Y", *(f"EXT-S{n}" for n in range(senders)))
    for n, offset in enumerate(offsets):
        case.pay(f"TX-C{n:02d}", f"EXT-S{n % senders}", "NMB-C", 100, offset)
    case.pay("TX-1", "NMB-C", "EXT-Y", 800, max(offsets))
    case.alert("TX-C00", "TX-1")
    return case
