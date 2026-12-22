"""Reads ledger records through the case graph: each is fetched the first time it is needed (plan §3.4)."""

import datetime as dt

from aml_agent.contracts import (
    Account,
    CallContext,
    DateSpan,
    GuardrailViolation,
    InvalidRecord,
    Source,
    SourceSystem,
    Transaction,
)
from aml_agent.graph import CaseGraph, Provenance
from aml_agent.ports import BankGateway, Clock

_ONE_DAY = dt.timedelta(days=1)


class LedgerReader:
    """Answers from the graph when it can. Otherwise it asks the bank and adds the record with its provenance.

    A read that fails raises the gateway's `BankError` and adds nothing.
    """

    def __init__(self, bank: BankGateway, clock: Clock, graph: CaseGraph, ctx: CallContext) -> None:
        self._bank = bank
        self._clock = clock
        self._graph = graph
        self._ctx = ctx

    def _provenance(self, record_id: str, endpoint: str) -> Provenance:
        # The service gives no as-of date for ledger records.
        source = Source(system=SourceSystem.LEDGER, record_id=record_id, as_of=None, retrieved_at=self._clock.now())
        return Provenance(source=source, endpoint=endpoint, asked_by=self._ctx.component)

    async def transaction(self, tx_id: str) -> Transaction:
        known = self._graph.transaction(tx_id)
        if known is not None:
            return known
        transaction = await self._bank.get_transaction(self._ctx, tx_id)
        self._graph.add_transaction(transaction, self._provenance(tx_id, "/v1/transactions/{tx_id}"))
        return transaction

    async def account(self, account_id: str) -> Account:
        known = self._graph.account(account_id)
        if known is not None:
            return known
        account = await self._bank.get_account(self._ctx, account_id)
        self._graph.add_account(account, self._provenance(account_id, "/v1/accounts/{account_id}"))
        return account

    async def ledger(self, account_id: str, span: DateSpan) -> tuple[tuple[InvalidRecord, ...], Source]:
        """Make sure the graph holds the account's ledger for `span`. Returns its unreadable records and its source.

        The request asks for one day more on each side, because the service compares dates as text and would drop
        a timestamp on the last day (B-02). Callers take the exact span from the graph, which holds each
        transaction ID once (B-07).
        """
        known = self._graph.ledger_read(account_id, span)
        if known is not None:
            return known
        if not (await self.account(account_id)).in_bank:
            raise GuardrailViolation(f"{account_id} is outside the bank, so it has no ledger to read")
        asked = DateSpan(date_from=span.date_from - _ONE_DAY, date_to=span.date_to + _ONE_DAY)
        listed = await self._bank.list_account_transactions(self._ctx, account_id, asked.date_from, asked.date_to)
        provenance = self._provenance(account_id, "/v1/accounts/{account_id}/transactions")
        for transaction in listed.transactions:
            source = provenance.source.model_copy(update={"record_id": transaction.tx_id})
            self._graph.add_transaction(transaction, provenance.model_copy(update={"source": source}))
        self._graph.add_ledger_read(account_id, span, listed.invalid, provenance)
        return listed.invalid, provenance.source
