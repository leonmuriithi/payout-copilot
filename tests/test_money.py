import unittest

from app.domain.money import (InvalidAmount, MissingRate, Money, RateTable,
                              UnsupportedCurrency)


class MoneyParsingTests(unittest.TestCase):
    def test_parses_exact_decimal_string_to_minor_units(self):
        self.assertEqual(Money.from_decimal_string("1250.50", "USD").minor, 125050)
        self.assertEqual(Money.from_decimal_string("1250.5", "USD").minor, 125050)
        self.assertEqual(Money.from_decimal_string("7", "USD").minor, 700)

    def test_respects_currency_exponent(self):
        self.assertEqual(Money.from_decimal_string("1500", "JPY").minor, 1500)       # 0 decimals
        self.assertEqual(Money.from_decimal_string("1.234", "KWD").minor, 1234)      # 3 decimals

    def test_rejects_excess_decimal_places_instead_of_rounding(self):
        with self.assertRaises(InvalidAmount):
            Money.from_decimal_string("10.005", "USD")
        with self.assertRaises(InvalidAmount):
            Money.from_decimal_string("10.5", "JPY")

    def test_rejects_non_plain_amounts(self):
        for bad in ["", "-5", "+5", "1e3", "1,000.00", "abc", "10.", ".5", " ", None, 12.5, True]:
            with self.assertRaises(InvalidAmount, msg=repr(bad)):
                Money.from_decimal_string(bad, "USD")

    def test_rejects_unsupported_currency(self):
        with self.assertRaises(UnsupportedCurrency):
            Money.from_decimal_string("10", "XXX")
        with self.assertRaises(UnsupportedCurrency):
            Money(100, "usd")

    def test_rejects_bad_minor_values(self):
        for bad in (-1, 1.5, True, "100"):
            with self.assertRaises(InvalidAmount, msg=repr(bad)):
                Money(bad, "USD")

    def test_formatting(self):
        self.assertEqual(str(Money(125050, "USD")), "1250.50 USD")
        self.assertEqual(str(Money(5, "USD")), "0.05 USD")
        self.assertEqual(str(Money(1500, "JPY")), "1500 JPY")

    def test_addition_requires_same_currency(self):
        self.assertEqual(Money(100, "USD") + Money(250, "USD"), Money(350, "USD"))
        with self.assertRaises(ValueError):
            Money(100, "USD") + Money(100, "EUR")


class RateTableTests(unittest.TestCase):
    def setUp(self):
        self.rates = RateTable({"KES": "0.0077", "EUR": "0.5", "JPY": "0.0067"})

    def test_converts_to_usd(self):
        self.assertEqual(self.rates.to_usd(Money.from_decimal_string("12500.00", "KES")),
                         Money(9625, "USD"))
        self.assertEqual(self.rates.to_usd(Money.from_decimal_string("1500", "JPY")),
                         Money(1005, "USD"))

    def test_usd_to_usd_is_identity(self):
        self.assertEqual(self.rates.to_usd(Money(12345, "USD")), Money(12345, "USD"))

    def test_uses_bankers_rounding(self):
        self.assertEqual(self.rates.to_usd(Money.from_decimal_string("0.25", "EUR")).minor, 12)  # 0.125
        self.assertEqual(self.rates.to_usd(Money.from_decimal_string("0.75", "EUR")).minor, 38)  # 0.375

    def test_converts_between_non_usd_currencies(self):
        converted = self.rates.convert(Money.from_decimal_string("100.00", "USD"), "KES")
        self.assertEqual(converted, Money(1298701, "KES"))

    def test_missing_rate_raises(self):
        with self.assertRaises(MissingRate):
            self.rates.to_usd(Money(100, "GBP"))

    def test_rejects_non_positive_rates(self):
        with self.assertRaises(ValueError):
            RateTable({"KES": "0"})


if __name__ == "__main__":
    unittest.main()
