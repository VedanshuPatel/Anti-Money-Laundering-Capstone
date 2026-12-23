"""The cost of a model call (ADR 0002). The prices are settings, because they change without the code changing."""

from dataclasses import dataclass
from decimal import Decimal

from aml_agent.contracts import Usage

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input_usd: Decimal
    output_usd: Decimal


def cost_usd(usage: Usage, price: Price) -> Decimal:
    return (usage.input_tokens * price.input_usd + usage.output_tokens * price.output_usd) / _MILLION
