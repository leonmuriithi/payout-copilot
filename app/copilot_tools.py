"""The tools the AI copilot may call. All are read-only; amounts come from services, never from the model."""
from .agent.guardrails import wrap_untrusted
from .agent.tools import ToolRegistry, ToolSpec
from .domain.invoice import Status
from . import services

STATUSES = [s.value for s in Status]


def build_registry(session):
    rates = services.load_rates(session)

    def view(invoice, contractor):
        data = services.invoice_view(invoice, contractor, rates)
        # Invoice descriptions are written by third parties, so label them as untrusted data.
        data["description"] = wrap_untrusted(data["description"])
        return data

    def search_invoices(args):
        rows = services.list_invoices(
            session, status=args.get("status"), contractor_name=args.get("contractor_name"),
            country=args.get("country"), currency=args.get("currency"),
            min_usd=args.get("min_usd"), limit=args.get("limit", 10))
        return {"count": len(rows), "invoices": [view(i, c) for i, c in rows]}

    def list_flagged(args):
        rows = services.list_invoices(session, flagged_only=True, limit=args.get("limit", 10))
        return {"count": len(rows), "invoices": [view(i, c) for i, c in rows]}

    def contractor_summary(args):
        return {"matches": services.contractor_summary(session, args["name"])}

    def spend_summary(args):
        return services.spend_report(session, args["group_by"], args.get("since_days"))

    registry = ToolRegistry()
    registry.register(ToolSpec(
        "search_invoices",
        "Search invoices. Filter by status, contractor name, 2-letter country code, currency, "
        "or minimum USD value. Returns amounts already converted to USD.",
        {"type": "object", "additionalProperties": False, "properties": {
            "status": {"type": "string", "enum": STATUSES},
            "contractor_name": {"type": "string", "maxLength": 100},
            "country": {"type": "string", "maxLength": 2},
            "currency": {"type": "string", "maxLength": 3},
            "min_usd": {"type": "number", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 25}}},
        search_invoices))
    registry.register(ToolSpec(
        "list_flagged_invoices",
        "List invoices that the anomaly rules flagged for review, with the reasons.",
        {"type": "object", "additionalProperties": False, "properties": {
            "limit": {"type": "integer", "minimum": 1, "maximum": 25}}},
        list_flagged))
    registry.register(ToolSpec(
        "contractor_summary",
        "Summarise one contractor's invoices: counts by status, total and average in USD.",
        {"type": "object", "additionalProperties": False, "required": ["name"], "properties": {
            "name": {"type": "string", "maxLength": 100}}},
        contractor_summary))
    registry.register(ToolSpec(
        "spend_summary",
        "Total spend in USD (rejected invoices excluded), grouped by currency, country, "
        "status or contractor, optionally limited to the last N days.",
        {"type": "object", "additionalProperties": False, "required": ["group_by"], "properties": {
            "group_by": {"type": "string", "enum": sorted(services.GROUP_KEYS)},
            "since_days": {"type": "integer", "minimum": 1, "maximum": 365}}},
        spend_summary))
    return registry
