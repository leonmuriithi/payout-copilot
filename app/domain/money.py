"""Exact money handling.

Amounts are integers in minor units (cents, etc.). Conversion uses Decimal with
banker's rounding. Floats are never used for money.
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
import re

# ISO 4217 minor-unit exponents for the currencies this demo supports.
CURRENCY_EXPONENTS = {
    "USD": 2, "EUR": 2, "GBP": 2, "KES": 2, "NGN": 2, "GHS": 2,
    "ZAR": 2, "INR": 2, "TZS": 2, "JPY": 0, "KWD": 3,
}

_AMOUNT_RE = re.compile(r"^\d{1,15}(\.\d+)?$")


class UnsupportedCurrency(ValueError):
    pass


class InvalidAmount(ValueError):
    pass


class MissingRate(ValueError):
    pass


def exponent(currency):
    if not isinstance(currency, str) or currency not in CURRENCY_EXPONENTS:
        raise UnsupportedCurrency(f"unsupported currency: {currency!r}")
    return CURRENCY_EXPONENTS[currency]


@dataclass(frozen=True)
class Money:
    minor: int
    currency: str

    def __post_init__(self):
        exponent(self.currency)
        if isinstance(self.minor, bool) or not isinstance(self.minor, int):
            raise InvalidAmount("minor units must be an integer")
        if self.minor < 0:
            raise InvalidAmount("amount cannot be negative")

    @classmethod
    def from_decimal_string(cls, text, currency):
        """Parse '1250.50'. Rejects floats, signs, and excess decimal places (no silent rounding)."""
        exp = exponent(currency)
        if not isinstance(text, str) or not _AMOUNT_RE.match(text.strip()):
            raise InvalidAmount("amount must be a plain positive decimal string, e.g. '1250.50'")
        value = Decimal(text.strip())
        if -value.as_tuple().exponent > exp:
            raise InvalidAmount(f"{currency} allows at most {exp} decimal places")
        return cls(int(value.scaleb(exp)), currency)

    def to_decimal(self):
        return Decimal(self.minor).scaleb(-exponent(self.currency))

    def __str__(self):
        return f"{format(self.to_decimal(), 'f')} {self.currency}"

    def __add__(self, other):
        if not isinstance(other, Money) or other.currency != self.currency:
            raise ValueError("cannot add different currencies; convert first")
        return Money(self.minor + other.minor, self.currency)


class RateTable:
    """Exchange rates expressed as USD per 1 unit of each currency."""

    def __init__(self, usd_per_unit):
        self._rates = {code: Decimal(str(rate)) for code, rate in usd_per_unit.items()}
        self._rates["USD"] = Decimal(1)
        for code, rate in self._rates.items():
            if rate <= 0:
                raise ValueError(f"rate for {code} must be positive")

    def rate(self, currency):
        try:
            return self._rates[currency]
        except KeyError:
            raise MissingRate(f"no exchange rate for {currency}") from None

    def convert(self, money, to_currency):
        usd_value = money.to_decimal() * self.rate(money.currency)
        target = usd_value / self.rate(to_currency)
        step = Decimal(1).scaleb(-exponent(to_currency))
        quantized = target.quantize(step, rounding=ROUND_HALF_EVEN)
        return Money(int(quantized.scaleb(exponent(to_currency))), to_currency)

    def to_usd(self, money):
        return self.convert(money, "USD")
