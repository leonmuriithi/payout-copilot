import unittest
from datetime import datetime, timedelta, timezone

from app.domain.anomaly import Candidate, HistoryItem, check_invoice
from app.domain.money import Money, RateTable

NOW = datetime(2026, 11, 1, tzinfo=timezone.utc)
RATES = RateTable({"KES": "0.0077", "EUR": "1.08"})


def usd(amount):
    return Money.from_decimal_string(amount, "USD")


def candidate(amount="500.00", number="INV-100", currency="USD", payout="USD", created_days_ago=365):
    return Candidate(number=number, amount=Money.from_decimal_string(amount, currency),
                     submitted_at=NOW, contractor_payout_currency=payout,
                     contractor_created_at=NOW - timedelta(days=created_days_ago))


def history(*amounts, start_days_ago=100):
    return [HistoryItem(number=f"INV-{i}", amount=usd(a),
                        submitted_at=NOW - timedelta(days=start_days_ago - i * 10))
            for i, a in enumerate(amounts, start=1)]


def codes(flags):
    return {f.code for f in flags}


class AnomalyTests(unittest.TestCase):
    def test_normal_invoice_has_no_flags(self):
        self.assertEqual(check_invoice(candidate("520.00"), history("500.00", "480.00", "510.00", "495.00"), RATES), [])

    def test_duplicate_number_is_flagged_case_insensitively(self):
        flags = check_invoice(candidate(number=" inv-2 "), history("100.00", "200.00"), RATES)
        self.assertIn("DUPLICATE_NUMBER", codes(flags))

    def test_duplicate_amount_within_window(self):
        hist = [HistoryItem("INV-1", usd("750.00"), NOW - timedelta(days=10))]
        self.assertIn("DUPLICATE_AMOUNT", codes(check_invoice(candidate("750.00"), hist, RATES)))

    def test_same_amount_long_ago_is_not_a_duplicate(self):
        hist = [HistoryItem("INV-1", usd("750.00"), NOW - timedelta(days=90))]
        self.assertNotIn("DUPLICATE_AMOUNT", codes(check_invoice(candidate("750.00"), hist, RATES)))

    def test_amount_spike_against_median(self):
        flags = check_invoice(candidate("2000.00"), history("500.00", "480.00", "510.00", "495.00"), RATES)
        self.assertEqual(codes(flags), {"AMOUNT_SPIKE"})

    def test_spike_needs_enough_history(self):
        self.assertNotIn("AMOUNT_SPIKE", codes(check_invoice(candidate("9000.00"), history("500.00", "480.00"), RATES)))

    def test_currency_mismatch(self):
        flags = check_invoice(candidate("100.00", currency="EUR", payout="KES"), [], RATES)
        self.assertIn("CURRENCY_MISMATCH", codes(flags))

    def test_new_contractor_with_large_invoice(self):
        flags = check_invoice(candidate("2500.00", created_days_ago=2), [], RATES)
        self.assertIn("NEW_CONTRACTOR_LARGE", codes(flags))

    def test_new_contractor_with_small_invoice_is_fine(self):
        self.assertEqual(check_invoice(candidate("150.00", created_days_ago=2), [], RATES), [])

    def test_unknown_rate_is_reported_not_crashed(self):
        c = Candidate("INV-9", Money.from_decimal_string("100.00", "GBP"), NOW, "GBP", NOW - timedelta(days=300))
        self.assertEqual(codes(check_invoice(c, [], RATES)), {"NO_FX_RATE"})

    def test_multiple_flags_can_fire_together(self):
        hist = history("500.00", "480.00", "510.00", "495.00")
        hist.append(HistoryItem("INV-OLD", usd("2000.00"), NOW - timedelta(days=5)))
        flags = check_invoice(candidate("2000.00", currency="USD", payout="KES"), hist, RATES)
        self.assertTrue({"DUPLICATE_AMOUNT", "CURRENCY_MISMATCH"} <= codes(flags))

    def test_every_flag_explains_itself(self):
        flags = check_invoice(candidate("2000.00", number="INV-1"), history("500.00", "480.00", "510.00"), RATES)
        self.assertTrue(flags and all(f.detail for f in flags))


if __name__ == "__main__":
    unittest.main()
