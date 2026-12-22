"""The Flow agent: traces the money and lists the funnel's raw facts (docs/contracts.md section 3.1).

It calls no model and never reads the registry, so holders enter the graph with their ID only. What it could not
read or did not follow is named in a flag, and what that means for the alert is left to the policy engine.
"""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from aml_agent.agents._ledger import LedgerReader
from aml_agent.contracts import (
    Account,
    AlertDetail,
    BankError,
    CallContext,
    DateSpan,
    Flag,
    FlowFindings,
    Funnel,
    FunnelCredit,
    FunnelDebit,
    Hop,
    InvalidRecord,
    StopReason,
    Transaction,
)
from aml_agent.graph import CaseGraph, qualifying_transfers
from aml_agent.policy import Parameters, span_days
from aml_agent.policy.settings_table import Alert2026Parameters
from aml_agent.ports import BankGateway, Clock

COMPONENT = "flow"


# ---------- parameters ----------
@dataclass(frozen=True)
class TraceParameters:
    """The tracing numbers of the alert procedure in force (section 2 of each edition). Both edges count."""

    window_days: int
    min_pct: Fraction
    max_pct: Fraction


@dataclass(frozen=True)
class FunnelParameters:
    """The funnel numbers of `POL-ALERT-2026` §5, and the lookback the client accepted (Q12)."""

    min_credits: int
    min_senders: int
    span_days: int
    lookback_days: int
    outflow_days: int


@dataclass(frozen=True)
class FlowParameters:
    """The numbers of the edition in force. `funnel` is None when that edition has no funnel test."""

    trace: TraceParameters
    funnel: FunnelParameters | None

    @classmethod
    def of(cls, parameters: Parameters) -> "FlowParameters":
        """Flow's share of the parameters in force."""
        alert, funnel = parameters.alert, None
        if isinstance(alert, Alert2026Parameters):
            funnel = FunnelParameters(
                min_credits=alert.funnel_min_credits,
                min_senders=alert.funnel_min_senders,
                span_days=span_days(alert, parameters.rulings),
                lookback_days=parameters.rulings.funnel.lookback_days.value,
                outflow_days=alert.funnel_outflow_days,
            )
        trace = TraceParameters(
            window_days=alert.trace_window_days, min_pct=alert.trace_min_pct, max_pct=alert.trace_max_pct
        )
        return cls(trace=trace, funnel=funnel)


# ---------- the agent ----------
async def run(
    alert: AlertDetail, parameters: FlowParameters, graph: CaseGraph, *, bank: BankGateway, clock: Clock
) -> FlowFindings:
    """Trace the last triggering debit and, when the edition has a funnel test, list the funnel's raw facts."""
    reader = LedgerReader(bank, clock, graph, CallContext(alert_id=alert.alert_id, component=COMPONENT))
    graph.add_holder(alert.customer_id)
    trace = await _Tracer(alert, parameters.trace, graph, reader).trace()
    if parameters.funnel is None:
        return trace
    funnel, flags = await _funnel(alert, parameters.funnel, graph, reader)
    return trace.model_copy(update={"funnel": funnel, "flags": _unique((*trace.flags, *flags))})


def _unique(flags: Sequence[Flag]) -> tuple[Flag, ...]:
    return tuple(dict.fromkeys(flags))


def _unreadable(records: Sequence[InvalidRecord]) -> list[Flag]:
    return [Flag(code="ledger_record_unreadable", subject_id=record.record_id) for record in records]


def _payments(transfers: Sequence[Transaction]) -> tuple[list[Transaction], list[Flag]]:
    """The transfers that moved money. A zero or negative one is never followed or counted, only flagged (B-03)."""
    paid = [transfer for transfer in transfers if transfer.amount_usd > 0]
    flags = [
        Flag(code="non_positive_amount", subject_id=transfer.tx_id)
        for transfer in transfers
        if transfer.amount_usd <= 0
    ]
    return paid, flags


# ---------- tracing ----------
@dataclass(frozen=True)
class _Move:
    """A transfer to follow, and how it was chosen."""

    transfer: Transaction
    ratio: Fraction
    days: int
    others: tuple[str, ...]


class _Tracer:
    """Follows one alert's money hop by hop (plan §6.1), keeping the holders known so far."""

    def __init__(self, alert: AlertDetail, parameters: TraceParameters, graph: CaseGraph, reader: LedgerReader) -> None:
        self._alert = alert
        self._parameters = parameters
        self._graph = graph
        self._reader = reader
        self._path = [alert.customer_id]
        self._accounts = {alert.account_id}
        self._hops: list[Hop] = []
        self._flags: list[Flag] = []

    async def trace(self) -> FlowFindings:
        debit = await self._triggering_debit()
        stop_reason = StopReason.INCOMPLETE if debit is None else await self._follow(debit)
        return FlowFindings(
            path=tuple(self._path),
            hops=tuple(self._hops),
            stop_reason=stop_reason,
            credited_account=debit.to_account if debit is not None else None,
            payment_date=debit.date if debit is not None else None,
            funnel=None,
            flags=_unique(self._flags),
        )

    def _flag(self, code: str, subject_id: str | None) -> None:
        self._flags.append(Flag(code=code, subject_id=subject_id))

    # ---------- where the trace starts ----------
    async def _triggering_debit(self) -> Transaction | None:
        """The last triggering transaction, or the only listed customer debit when the last is not one (B-04).

        None when there is no such debit, more than one, or a record that would decide it can't be read.
        """
        listed = list(dict.fromkeys(self._alert.triggered_transactions))
        for tx_ids in (listed[-1:], listed):
            debits = await self._customer_debits(tx_ids)
            if debits is None:
                return None
            if len(debits) == 1:
                return self._start(debits[0], inferred=debits[0].tx_id != listed[-1])
        self._flag("triggering_debit_unknown", self._alert.alert_id)
        return None

    async def _customer_debits(self, tx_ids: Sequence[str]) -> list[Transaction] | None:
        found = []
        for tx_id in tx_ids:
            try:
                transaction = await self._reader.transaction(tx_id)
            except BankError:
                self._flag("transaction_unreadable", tx_id)
                return None
            if transaction.from_account == self._alert.account_id:
                found.append(transaction)
        return found

    def _start(self, debit: Transaction, *, inferred: bool) -> Transaction | None:
        paid, flags = _payments([debit])
        self._flags += flags
        if inferred:
            self._flag("triggering_debit_inferred", debit.tx_id)
        return debit if paid else None

    # ---------- hop by hop ----------
    async def _follow(self, debit: Transaction) -> StopReason:
        move = _Move(transfer=debit, ratio=Fraction(1), days=0, others=())
        while True:
            account_id = move.transfer.to_account
            try:
                account = await self._reader.account(account_id)
            except BankError:
                self._flag("account_unreadable", account_id)
                return StopReason.INCOMPLETE
            ended = self._arrive(move, account)
            if ended is not None:
                return ended
            following = await self._next_move(move.transfer)
            if isinstance(following, StopReason):
                return following
            move = following

    def _arrive(self, move: _Move, account: Account) -> StopReason | None:
        """Record the hop and its holder. Returns why the path ends here, or None when tracing goes on."""
        transfer = move.transfer
        self._hops.append(
            Hop(
                tx_id=transfer.tx_id,
                from_account=transfer.from_account,
                to_account=transfer.to_account,
                holder_id=account.holder_id,
                date=transfer.date,
                amount=transfer.amount_usd,
                ratio=move.ratio,
                days=move.days,
                other_candidates=move.others,
                source=self._graph.provenance(transfer.tx_id).source,
            )
        )
        # A move to the customer's own second account before any other holder is an ordinary hop (client, Q5).
        returned = account.holder_id == self._alert.customer_id and len(self._path) > 1
        if account.holder_id != self._path[-1]:
            self._path.append(account.holder_id)
        if returned:
            return StopReason.RETURNED_TO_CUSTOMER
        if account.account_id in self._accounts:
            self._flag("flow_loop", account.account_id)
            return StopReason.LOOP
        self._accounts.add(account.account_id)
        return None if account.in_bank else StopReason.OTHER_BANK

    async def _next_move(self, received: Transaction) -> _Move | StopReason:
        """The transfer that carries `received` on, or why there is none."""
        account_id = received.to_account
        window = DateSpan(
            date_from=received.date, date_to=received.date + dt.timedelta(days=self._parameters.window_days)
        )
        try:
            invalid, _ = await self._reader.ledger(account_id, window)
        except BankError:
            self._flag("ledger_unreadable", account_id)
            return StopReason.INCOMPLETE
        outgoing, flags = _payments(self._graph.outgoing(account_id, window))
        self._flags += [*_unreadable(invalid), *flags]
        candidates = qualifying_transfers(
            received,
            outgoing,
            window_days=self._parameters.window_days,
            min_pct=self._parameters.min_pct,
            max_pct=self._parameters.max_pct,
        )
        if not candidates:
            self._flag_split(received, outgoing)
            # An unreadable record may be the transfer that qualifies, so "nothing qualifies" is not shown.
            return StopReason.INCOMPLETE if invalid else StopReason.NO_QUALIFYING_TRANSFER
        chosen, *others = candidates
        return _Move(
            transfer=chosen,
            ratio=Fraction(chosen.amount_usd) / Fraction(received.amount_usd),
            days=(chosen.date - received.date).days,
            others=tuple(transfer.tx_id for transfer in others),
        )

    def _flag_split(self, received: Transaction, outgoing: Sequence[Transaction]) -> None:
        """Note smaller transfers that together could carry the money on. The path still ends (T-06)."""
        smaller = [transfer.amount_usd for transfer in outgoing if transfer.amount_usd < received.amount_usd]
        enough = Fraction(sum(smaller)) * 100 >= self._parameters.min_pct * Fraction(received.amount_usd)
        if len(smaller) > 1 and enough:
            self._flag("split_onward_transfer", received.to_account)


# ---------- funnel ----------
async def _funnel(
    alert: AlertDetail, parameters: FunnelParameters, graph: CaseGraph, reader: LedgerReader
) -> tuple[Funnel | None, list[Flag]]:
    """The funnel's raw ledger facts (OP-37). None, with a flag, when the customer's ledger can't be read."""
    lookback = DateSpan(
        date_from=alert.alert_date - dt.timedelta(days=parameters.lookback_days), date_to=alert.alert_date
    )
    ledger_span = DateSpan(
        date_from=lookback.date_from, date_to=lookback.date_to + dt.timedelta(days=parameters.outflow_days)
    )
    try:
        if not (await reader.account(alert.account_id)).in_bank:
            return None, [Flag(code="funnel_ledger_unreadable", subject_id=alert.account_id)]
        invalid, source = await reader.ledger(alert.account_id, ledger_span)
    except BankError:
        return None, [Flag(code="funnel_ledger_unreadable", subject_id=alert.account_id)]
    received, credit_flags = _payments(graph.incoming(alert.account_id, lookback))
    sent, debit_flags = _payments(graph.outgoing(alert.account_id, ledger_span))
    senders, sender_flags = await _senders(received, reader)
    triggering = set(alert.triggered_transactions)
    credits = tuple(
        FunnelCredit(
            tx_id=credit.tx_id,
            date=credit.date,
            amount=credit.amount_usd,
            from_account=credit.from_account,
            sender_id=senders[credit.from_account],
            triggering=credit.tx_id in triggering,
        )
        for credit in received
    )
    debits = tuple(
        FunnelDebit(tx_id=debit.tx_id, date=debit.date, amount=debit.amount_usd, triggering=debit.tx_id in triggering)
        for debit in sent
    )
    funnel = Funnel(
        account_id=alert.account_id,
        lookback=lookback,
        ledger_span=ledger_span,
        credits=credits,
        debits=debits,
        raw_counts_met=_raw_counts_met(credits, parameters),
        source=source,
    )
    return funnel, [*_unreadable(invalid), *credit_flags, *debit_flags, *sender_flags]


async def _senders(received: Sequence[Transaction], reader: LedgerReader) -> tuple[dict[str, str | None], list[Flag]]:
    """The holder of each sending account, or None and a flag when its record can't be read (B-06)."""
    senders: dict[str, str | None] = {}
    flags = []
    for account_id in dict.fromkeys(credit.from_account for credit in received):
        try:
            senders[account_id] = (await reader.account(account_id)).holder_id
        except BankError:
            senders[account_id] = None
            flags.append(Flag(code="account_unreadable", subject_id=account_id))
    return senders, flags


def _raw_counts_met(credits: Sequence[FunnelCredit], parameters: FunnelParameters) -> bool:
    """Whether any span reaches both counts, with every sender counted as if it qualified (plan §6.6 stage 1).

    Credits are within `span_days` when the last is dated at most that many days after the first (OP-19). An
    account whose holder is unknown counts as a sender of its own, so an unread record never ends the test here.
    """
    for first in credits:
        span = [credit for credit in credits if 0 <= (credit.date - first.date).days <= parameters.span_days]
        senders = {("holder", c.sender_id) if c.sender_id is not None else ("account", c.from_account) for c in span}
        if len(span) >= parameters.min_credits and len(senders) >= parameters.min_senders:
            return True
    return False
