"""What a model call costs: its tokens at the price of the platform that answered (ADR 0002)."""

from decimal import Decimal

import pytest

from aml_agent.contracts import Usage
from aml_agent.observability.cost import Price, cost_usd

PRICE = Price(input_usd=Decimal("2.00"), output_usd=Decimal("10.00"))


@pytest.mark.parametrize(
    ("tokens_in", "tokens_out", "expected"),
    [
        pytest.param(1_000_000, 0, "2.00", id="a-million-in"),
        pytest.param(0, 1_000_000, "10.00", id="a-million-out"),
        pytest.param(12_000, 800, "0.032", id="both"),
        pytest.param(0, 0, "0", id="none"),
    ],
)
def test_cost_is_each_kind_of_token_at_its_price_per_million(tokens_in, tokens_out, expected):
    cost = cost_usd(Usage(input_tokens=tokens_in, output_tokens=tokens_out), PRICE)

    assert cost == Decimal(expected)
