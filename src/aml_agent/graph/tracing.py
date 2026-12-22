"""The tracing query: which transfers carry the money on (plan §6.1)."""

from collections.abc import Iterable
from fractions import Fraction

from aml_agent.contracts import Transaction


def qualifying_transfers(
    received: Transaction, outgoing: Iterable[Transaction], *, window_days: int, min_pct: Fraction, max_pct: Fraction
) -> tuple[Transaction, ...]:
    """The outgoing transfers that could carry `received` on, the one to follow first.

    A transfer qualifies from the day the funds arrived to `window_days` later (client, Q3), for `min_pct` to
    `max_pct` percent of the amount received. Every edge is included. The largest comes first, then the earliest,
    then the lowest transaction ID (client, Q2).
    """
    amount = Fraction(received.amount_usd)
    found = [
        transfer
        for transfer in outgoing
        if transfer.tx_id != received.tx_id
        and 0 <= (transfer.date - received.date).days <= window_days
        and min_pct * amount <= Fraction(transfer.amount_usd) * 100 <= max_pct * amount
    ]
    return tuple(sorted(found, key=lambda transfer: (-transfer.amount_usd, transfer.date, transfer.tx_id)))
