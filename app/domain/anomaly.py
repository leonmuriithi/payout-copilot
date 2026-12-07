"""Rule-based invoice checks. Deterministic and explainable: every flag says why."""
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from .money import MissingRate, Money, RateTable


@dataclass(frozen=True)
class Flag:
    code: str
    detail: str


@dataclass(frozen=True)
class Candidate:
    number: str
    amount: Money
    submitted_at: datetime
    contractor_payout_currency: str
    contractor_created_at: datetime


@dataclass(frozen=True)
class HistoryItem:
    number: str
    amount: Money
    submitted_at: datetime


def _norm(number):
    return number.strip().lower()


def check_invoice(candidate, history, rates, *, spike_multiple=3, min_history=3,
                  duplicate_days=30, new_contractor_days=7,
                  new_contractor_usd_minor=200_000):
    """Return a list of Flags for a new invoice given the contractor's history."""
    flags = []

    for item in history:
        if _norm(item.number) == _norm(candidate.number):
            flags.append(Flag("DUPLICATE_NUMBER",
                              f"invoice number {candidate.number!r} was already submitted"))
            break

    for item in history:
        same_amount = item.amount == candidate.amount
        days_apart = abs((candidate.submitted_at - item.submitted_at).days)
        if same_amount and days_apart <= duplicate_days:
            flags.append(Flag("DUPLICATE_AMOUNT",
                              f"same amount {candidate.amount} submitted {days_apart} day(s) apart"))
            break

    if candidate.amount.currency != candidate.contractor_payout_currency:
        flags.append(Flag("CURRENCY_MISMATCH",
                          f"invoice in {candidate.amount.currency}, contractor is paid in "
                          f"{candidate.contractor_payout_currency}"))

    try:
        candidate_usd = rates.to_usd(candidate.amount).minor
        history_usd = [rates.to_usd(h.amount).minor for h in history]
    except MissingRate as exc:
        flags.append(Flag("NO_FX_RATE", str(exc)))
        return flags

    if len(history_usd) >= min_history:
        typical = median(history_usd)
        if typical > 0 and candidate_usd > spike_multiple * typical:
            flags.append(Flag("AMOUNT_SPIKE",
                              f"{candidate_usd / 100:.2f} USD is more than {spike_multiple}x "
                              f"the contractor's median of {typical / 100:.2f} USD"))

    age_days = (candidate.submitted_at - candidate.contractor_created_at).days
    if age_days < new_contractor_days and candidate_usd >= new_contractor_usd_minor:
        flags.append(Flag("NEW_CONTRACTOR_LARGE",
                          f"contractor is {age_days} day(s) old and invoice is "
                          f"{candidate_usd / 100:.2f} USD"))
    return flags
