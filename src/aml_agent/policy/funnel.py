"""The funnel recount: stage 2 of plan §6.6, once Ownership has read each sender's entity record.

The pipeline calls it to decide whether the comparison with the KYC profile is worth a model call (step 5b), and the
funnel rule calls it for its verdict, so both work from the same numbers.
"""

import datetime as dt
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from aml_agent.contracts import Funnel, FunnelCredit, FunnelSender, SenderType
from aml_agent.policy.rulings import Rulings
from aml_agent.policy.settings_table import Alert2026Parameters


@dataclass(frozen=True)
class FunnelSpan:
    """The credits from unrelated individuals between two dates, and how much of their total left the account."""

    first: dt.date
    last: dt.date
    credits: int
    senders: int
    total: Fraction
    outflow: Fraction
    counts_met: bool
    outflow_met: bool

    @property
    def met(self) -> bool:
        return self.counts_met and self.outflow_met

    @property
    def outflow_pct(self) -> Fraction:
        return self.outflow * 100 / self.total


@dataclass(frozen=True)
class FunnelRecount:
    """`span` is the one that comes closest, or None with no credit from an unrelated individual.

    `turns_on_unknown` is true when the counts and the outflow hold only if senders we can't place are unrelated
    individuals.
    """

    span: FunnelSpan | None
    turns_on_unknown: bool

    @property
    def met(self) -> bool:
        return self.span is not None and self.span.met


def span_days(parameters: Alert2026Parameters, rulings: Rulings) -> int:
    """The most days between the first and the last credit "within ten days" (OP-19)."""
    inclusive = rulings.funnel.window_edge.value == "inclusive"
    return parameters.funnel_span_days if inclusive else parameters.funnel_span_days - 1


def recount(
    funnel: Funnel, senders: Sequence[FunnelSender], parameters: Alert2026Parameters, rulings: Rulings
) -> FunnelRecount:
    """Count again with unrelated individuals only. Any span of ten days may meet the test (client, Q12)."""
    counts = {sender.entity_id: _counts(sender) for sender in senders}
    span = _closest(funnel, _from(funnel, counts, {True}), parameters, rulings)
    if span is not None and span.met:
        return FunnelRecount(span=span, turns_on_unknown=False)
    widest = _closest(funnel, _from(funnel, counts, {True, None}), parameters, rulings)
    return FunnelRecount(span=span, turns_on_unknown=widest is not None and widest.met)


def _counts(sender: FunnelSender) -> bool | None:
    """Whether a sender is an unrelated individual (OP-01), or None when a record needed to tell is unread (OP-02)."""
    if sender.type is SenderType.COMPANY or sender.related is True:
        return False
    return None if sender.type is SenderType.UNKNOWN or sender.related is None else True


def _from(
    funnel: Funnel, counts: Mapping[str, bool | None], wanted: Collection[bool | None]
) -> list[tuple[str, FunnelCredit]]:
    """Each credit whose sender is wanted, with who sent it. An unread account stands for its holder."""
    return [
        (credit.sender_id or credit.from_account, credit)
        for credit in funnel.credits
        if counts.get(credit.sender_id or "") in wanted
    ]


def _closest(
    funnel: Funnel, credits: list[tuple[str, FunnelCredit]], parameters: Alert2026Parameters, rulings: Rulings
) -> FunnelSpan | None:
    spans = _spans(funnel, credits, parameters, span_days(parameters, rulings))
    return max(spans, key=lambda span: (span.met, span.counts_met, span.credits, span.outflow_pct), default=None)


def _spans(
    funnel: Funnel, credits: list[tuple[str, FunnelCredit]], parameters: Alert2026Parameters, days: int
) -> Iterator[FunnelSpan]:
    dates = sorted({credit.date for _, credit in credits})
    for first in dates:
        for last in dates:
            if not 0 <= (last - first).days <= days:
                continue
            inside = [(sender, credit) for sender, credit in credits if first <= credit.date <= last]
            total = sum((Fraction(credit.amount) for _, credit in inside), Fraction())
            leaves_by = last + dt.timedelta(days=parameters.funnel_outflow_days)
            outflow = sum(
                (Fraction(debit.amount) for debit in funnel.debits if first <= debit.date <= leaves_by), Fraction()
            )
            senders = {sender for sender, _ in inside}
            yield FunnelSpan(
                first=first,
                last=last,
                credits=len(inside),
                senders=len(senders),
                total=total,
                outflow=outflow,
                counts_met=len(inside) >= parameters.funnel_min_credits
                and len(senders) >= parameters.funnel_min_senders,
                outflow_met=outflow * 100 >= parameters.funnel_outflow_min_pct * total,
            )
