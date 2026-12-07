"""Application services: the only place that combines the database with the domain rules."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .domain.anomaly import Candidate, HistoryItem, check_invoice
from .domain.invoice import Status, authorise_transition
from .domain.money import MissingRate, Money, RateTable, exponent
from .errors import Conflict, NotFound, ValidationFailed
from .models import (AgentRun, AuditLog, Contractor, ExchangeRate, Invoice, User, utcnow)
from .security import verify_password, verify_unknown_user


@dataclass(frozen=True)
class Actor:
    username: str
    role: str


def as_utc(value):
    """SQLite returns naive datetimes; PostgreSQL returns aware ones. Normalise to aware UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _like(text):
    """Escape LIKE wildcards so user input is matched literally."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def audit(session, actor, action, entity, entity_id, detail=None):
    session.add(AuditLog(actor=actor.username, action=action, entity=entity,
                         entity_id=str(entity_id), detail=detail or {}))


# ---------- users ----------
def authenticate(session, username, password):
    user = session.scalar(select(User).where(User.username == username))
    if user is None:
        verify_unknown_user(password)
        return None
    return user if verify_password(password, user.password_hash) else None


# ---------- rates ----------
def load_rates(session):
    rows = session.scalars(select(ExchangeRate)).all()
    return RateTable({row.currency: row.usd_per_unit for row in rows})


def invoice_money(invoice):
    return Money(invoice.amount_minor, invoice.currency)


def invoice_usd_minor(invoice, rates):
    try:
        return rates.to_usd(invoice_money(invoice)).minor
    except MissingRate:
        return None


# ---------- contractors ----------
def create_contractor(session, actor, name, email, country, payout_currency, created_at=None):
    exponent(payout_currency)                                  # raises UnsupportedCurrency
    contractor = Contractor(name=name.strip(), email=email.strip().lower(),
                            country=country.upper(), payout_currency=payout_currency,
                            created_at=created_at or utcnow())
    session.add(contractor)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise Conflict("a contractor with this email already exists") from None
    audit(session, actor, "contractor.create", "contractor", contractor.id,
          {"name": contractor.name, "country": contractor.country})
    session.commit()
    return contractor


def list_contractors(session):
    return list(session.scalars(select(Contractor).order_by(Contractor.name)))


# ---------- invoices ----------
def submit_invoice(session, actor, contractor_id, number, amount, currency,
                   description="", idempotency_key=None, submitted_at=None):
    """Create an invoice, run anomaly checks, and return (invoice, created).

    With an idempotency key, retrying the same request returns the original invoice instead of
    creating a duplicate; reusing a key with a different payload is a conflict.
    """
    contractor = session.get(Contractor, contractor_id)
    if contractor is None:
        raise NotFound("contractor not found")
    number = (number or "").strip()
    if not number:
        raise ValidationFailed("invoice number is required")
    money = Money.from_decimal_string(amount, currency)
    if money.minor <= 0:
        raise ValidationFailed("amount must be greater than zero")

    if idempotency_key:
        existing = _by_idempotency_key(session, idempotency_key)
        if existing is not None:
            return _replay(existing, contractor_id, number, money), False

    submitted_at = submitted_at or utcnow()
    history = [
        HistoryItem(row.number, invoice_money(row), as_utc(row.submitted_at))
        for row in session.scalars(
            select(Invoice)
            .where(Invoice.contractor_id == contractor.id, Invoice.status != Status.REJECTED.value)
            .order_by(Invoice.submitted_at.desc()).limit(50))
    ]
    flags = check_invoice(
        Candidate(number, money, as_utc(submitted_at), contractor.payout_currency,
                  as_utc(contractor.created_at)),
        history, load_rates(session))

    invoice = Invoice(
        contractor_id=contractor.id, number=number, amount_minor=money.minor, currency=money.currency,
        description=description or "", flags=[{"code": f.code, "detail": f.detail} for f in flags],
        status=(Status.FLAGGED if flags else Status.SUBMITTED).value,
        submitted_at=submitted_at, idempotency_key=idempotency_key or None)
    session.add(invoice)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()                                      # lost a race on the idempotency key
        existing = _by_idempotency_key(session, idempotency_key) if idempotency_key else None
        if existing is None:
            raise
        return _replay(existing, contractor_id, number, money), False

    audit(session, actor, "invoice.submit", "invoice", invoice.id,
          {"number": number, "amount": str(money), "flags": [f.code for f in flags]})
    session.commit()
    return invoice, True


def _by_idempotency_key(session, key):
    return session.scalar(select(Invoice).where(Invoice.idempotency_key == key))


def _replay(existing, contractor_id, number, money):
    same = (existing.contractor_id == contractor_id and existing.number == number
            and existing.amount_minor == money.minor and existing.currency == money.currency)
    if not same:
        raise Conflict("Idempotency-Key was already used with a different request")
    return existing


def decide_invoice(session, actor, invoice_id, target, note=None):
    """Move an invoice to a new status. Row-locked so two approvers cannot both succeed."""
    invoice = session.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    if invoice is None:
        raise NotFound("invoice not found")
    authorise_transition(invoice.status, target, actor.role)    # may raise InvalidTransition/PermissionDenied
    previous = invoice.status
    invoice.status = Status(target).value
    invoice.decided_by = actor.username
    invoice.decided_at = utcnow()
    audit(session, actor, f"invoice.{invoice.status.lower()}", "invoice", invoice.id,
          {"from": previous, "note": note})
    session.commit()
    return invoice


def get_invoice(session, invoice_id):
    row = session.execute(
        select(Invoice, Contractor).join(Contractor, Invoice.contractor_id == Contractor.id)
        .where(Invoice.id == invoice_id)).first()
    if row is None:
        raise NotFound("invoice not found")
    return row


def list_invoices(session, *, status=None, contractor_name=None, country=None, currency=None,
                  flagged_only=False, min_usd=None, limit=25, offset=0):
    stmt = select(Invoice, Contractor).join(Contractor, Invoice.contractor_id == Contractor.id)
    if flagged_only:
        status = Status.FLAGGED.value
    if status:
        stmt = stmt.where(Invoice.status == status)
    if contractor_name:
        stmt = stmt.where(Contractor.name.ilike(_like(contractor_name), escape="\\"))
    if country:
        stmt = stmt.where(Contractor.country == country.upper())
    if currency:
        stmt = stmt.where(Invoice.currency == currency.upper())
    stmt = stmt.order_by(Invoice.submitted_at.desc(), Invoice.id)

    if min_usd is None:
        return [tuple(r) for r in session.execute(stmt.limit(limit).offset(offset)).all()]

    rates = load_rates(session)                                 # USD filter needs conversion
    threshold = int(round(float(min_usd) * 100))
    matches = []
    for invoice, contractor in session.execute(stmt.limit(1000)).all():
        usd = invoice_usd_minor(invoice, rates)
        if usd is not None and usd >= threshold:
            matches.append((invoice, contractor))
    return matches[offset: offset + limit]


def invoice_view(invoice, contractor, rates):
    usd = invoice_usd_minor(invoice, rates)
    return {
        "id": str(invoice.id),
        "number": invoice.number,
        "contractor": contractor.name,
        "contractor_id": str(contractor.id),
        "country": contractor.country,
        "amount": str(invoice_money(invoice)),
        "amount_usd": str(Money(usd, "USD")) if usd is not None else None,
        "status": invoice.status,
        "flags": invoice.flags or [],
        "description": invoice.description,
        "submitted_at": as_utc(invoice.submitted_at).isoformat(),
        "decided_by": invoice.decided_by,
    }


# ---------- reporting ----------
GROUP_KEYS = {
    "currency": lambda inv, con: inv.currency,
    "country": lambda inv, con: con.country,
    "status": lambda inv, con: inv.status,
    "contractor": lambda inv, con: con.name,
}


def spend_report(session, group_by, since_days=None):
    """Totals in USD (excluding rejected invoices), grouped by currency/country/status/contractor."""
    if group_by not in GROUP_KEYS:
        raise ValidationFailed(f"group_by must be one of {sorted(GROUP_KEYS)}")
    stmt = (select(Invoice, Contractor).join(Contractor, Invoice.contractor_id == Contractor.id)
            .where(Invoice.status != Status.REJECTED.value))
    if since_days:
        stmt = stmt.where(Invoice.submitted_at >= utcnow() - timedelta(days=since_days))

    rates = load_rates(session)
    groups, unconverted = {}, 0
    for invoice, contractor in session.execute(stmt).all():
        usd = invoice_usd_minor(invoice, rates)
        if usd is None:
            unconverted += 1
            continue
        bucket = groups.setdefault(GROUP_KEYS[group_by](invoice, contractor), [0, 0])
        bucket[0] += 1
        bucket[1] += usd
    rows = [{"key": key, "invoices": count, "total_usd": str(Money(total, "USD"))}
            for key, (count, total) in sorted(groups.items(), key=lambda kv: -kv[1][1])]
    grand = sum(total for _, total in groups.values())
    return {"group_by": group_by, "rows": rows, "grand_total_usd": str(Money(grand, "USD")),
            "invoices_without_fx_rate": unconverted}


def contractor_summary(session, name):
    contractors = list(session.scalars(
        select(Contractor).where(Contractor.name.ilike(_like(name), escape="\\")).limit(5)))
    if not contractors:
        raise NotFound(f"no contractor matching {name!r}")
    rates = load_rates(session)
    summaries = []
    for contractor in contractors:
        invoices = list(session.scalars(select(Invoice).where(Invoice.contractor_id == contractor.id)))
        by_status, total, converted = {}, 0, 0
        for inv in invoices:
            by_status[inv.status] = by_status.get(inv.status, 0) + 1
            usd = invoice_usd_minor(inv, rates)
            if usd is not None and inv.status != Status.REJECTED.value:
                total += usd
                converted += 1
        summaries.append({
            "contractor": contractor.name, "country": contractor.country,
            "payout_currency": contractor.payout_currency, "invoice_count": len(invoices),
            "by_status": by_status, "total_usd": str(Money(total, "USD")),
            "average_usd": str(Money(total // converted, "USD")) if converted else None,
        })
    return summaries


# ---------- copilot accounting ----------
def copilot_tokens_used_today(session, username):
    start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    used = session.scalar(
        select(func.coalesce(func.sum(AgentRun.input_tokens + AgentRun.output_tokens), 0))
        .where(AgentRun.username == username, AgentRun.at >= start))
    return int(used or 0)


def record_agent_run(session, actor, question, result):
    run = AgentRun(
        username=actor.username, question=question, iterations=result.iterations,
        input_tokens=result.input_tokens, output_tokens=result.output_tokens,
        cost_usd=result.cost_usd, truncated=result.truncated,
        tool_calls=[{"name": c.name, "args": c.args, "ok": c.ok} for c in result.tool_calls])
    session.add(run)
    session.commit()
    return run
