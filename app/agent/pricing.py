from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Pricing:
    """USD per million tokens. Set from the provider's current price list via configuration."""
    input_per_mtok: Decimal
    output_per_mtok: Decimal


def cost_usd(pricing, input_tokens, output_tokens):
    total = (Decimal(input_tokens) * pricing.input_per_mtok
             + Decimal(output_tokens) * pricing.output_per_mtok) / Decimal(1_000_000)
    return total.quantize(Decimal("0.000001"))
