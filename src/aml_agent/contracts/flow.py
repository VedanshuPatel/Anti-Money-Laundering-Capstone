"""What the Flow agent finds (plan §3.1, §6.1, §6.6; docs/contracts.md section 3.1)."""

import datetime as dt
from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, model_validator

from aml_agent.contracts.base import Amount, Contract, DateSpan, ExactFraction, Flag, Source


class StopReason(StrEnum):
    OTHER_BANK = "other_bank"
    RETURNED_TO_CUSTOMER = "returned_to_customer"
    NO_QUALIFYING_TRANSFER = "no_qualifying_transfer"
    LOOP = "loop"
    INCOMPLETE = "incomplete"


class Hop(Contract):
    """One transfer followed. `ratio` is the amount sent over the amount received, exact."""

    tx_id: str
    from_account: str
    to_account: str
    holder_id: str
    date: dt.date
    amount: Amount
    ratio: ExactFraction
    days: Annotated[int, Field(ge=0)]
    other_candidates: tuple[str, ...]
    source: Source


class FunnelCredit(Contract):
    """A credit in the lookback. `sender_id` is None when the sender's account record can't be read (B-06)."""

    tx_id: str
    date: dt.date
    amount: Amount
    from_account: str
    sender_id: str | None
    triggering: bool


class FunnelDebit(Contract):
    tx_id: str
    date: dt.date
    amount: Amount
    triggering: bool


class Funnel(Contract):
    """The raw ledger facts of the funnel test, stage 1 of plan §6.6 (OP-37).

    Credits come only from `lookback`. `ledger_span` is what was read: the lookback and the days after it that the
    outflow test may use. `raw_counts_met` counts every sender as if each qualified. The total and the outflow
    share are not here: step 5b works them out once Ownership has checked the senders.
    """

    account_id: str
    lookback: DateSpan
    ledger_span: DateSpan
    credits: tuple[FunnelCredit, ...]
    debits: tuple[FunnelDebit, ...]
    raw_counts_met: bool
    source: Source

    @model_validator(mode="after")
    def _inside_spans(self) -> Self:
        if not (
            self.ledger_span.contains(self.lookback.date_from) and self.ledger_span.contains(self.lookback.date_to)
        ):
            raise ValueError("the lookback is not inside the ledger span")
        for credit in self.credits:
            if not self.lookback.contains(credit.date):
                raise ValueError(f"credit {credit.tx_id} is outside the lookback")
        for debit in self.debits:
            if not self.ledger_span.contains(debit.date):
                raise ValueError(f"debit {debit.tx_id} is outside the ledger span")
        return self


class FlowFindings(Contract):
    """The traced path and the funnel's raw facts.

    `path` lists holders in order, starting with the customer. On failure it lists the holders known so far and
    `stop_reason` is `incomplete`. `funnel` is None when the alert procedure in force has no funnel test, or, with the
    flag `funnel_ledger_unreadable`, when the customer's own ledger can't be read.
    """

    path: tuple[str, ...]
    hops: tuple[Hop, ...]
    stop_reason: StopReason
    credited_account: str | None
    payment_date: dt.date | None
    funnel: Funnel | None
    flags: tuple[Flag, ...] = ()
