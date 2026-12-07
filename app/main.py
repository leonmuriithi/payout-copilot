from typing import Optional
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import services
from .agent.copilot import Copilot
from .agent.guardrails import Limits
from .agent.llm import AnthropicClient, LLMError
from .agent.pricing import Pricing
from .config import get_settings
from .copilot_tools import build_registry
from .db import make_engine, make_session_factory
from .domain.invoice import InvalidTransition, PermissionDenied, Status, has_role
from .domain.money import InvalidAmount, MissingRate, UnsupportedCurrency
from .errors import (BudgetExceeded, Conflict, CopilotUnavailable, NotFound,
                     ValidationFailed)
from .schemas import ContractorIn, CopilotIn, DecisionIn, InvoiceIn, LoginIn
from .security import InvalidToken, create_token, decode_token
from .services import Actor


def default_llm_factory(settings):
    if not settings.anthropic_api_key:
        raise CopilotUnavailable("copilot is not configured: set ANTHROPIC_API_KEY")
    return AnthropicClient(settings.anthropic_model, api_key=settings.anthropic_api_key)


def create_app(settings=None, session_factory=None, llm_factory=None):
    settings = settings or get_settings()
    if session_factory is None:
        session_factory = make_session_factory(make_engine(settings.database_url))
    llm_factory = llm_factory or default_llm_factory

    app = FastAPI(title="Payout Copilot", version="1.0.0",
                  description="Contractor payments API with an AI finance copilot.")
    bearer = HTTPBearer(auto_error=False)

    # ---------- dependencies ----------
    def get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def current_actor(credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer)):
        headers = {"WWW-Authenticate": "Bearer"}
        if credentials is None:
            raise HTTPException(401, "missing bearer token", headers=headers)
        try:
            claims = decode_token(settings.jwt_secret, credentials.credentials)
        except InvalidToken:
            raise HTTPException(401, "invalid or expired token", headers=headers) from None
        return Actor(claims["sub"], claims["role"])

    def require(minimum):
        def dependency(actor: Actor = Depends(current_actor)):
            if not has_role(actor.role, minimum):
                raise HTTPException(403, f"{minimum} role required")
            return actor
        return dependency

    # ---------- error mapping ----------
    def reply(status, exc):
        return JSONResponse(status_code=status, content={"detail": str(exc)})

    for exc_types, status in [
        ((InvalidAmount, UnsupportedCurrency, ValidationFailed, MissingRate), 422),
        ((NotFound,), 404),
        ((Conflict, InvalidTransition), 409),
        ((PermissionDenied,), 403),
        ((BudgetExceeded,), 429),
        ((CopilotUnavailable,), 503),
    ]:
        for exc_type in exc_types:
            app.add_exception_handler(exc_type, lambda request, exc, s=status: reply(s, exc))

    @app.exception_handler(LLMError)
    async def llm_error(request, exc):
        return JSONResponse(status_code=502, content={"detail": "The AI service is unavailable. Try again later."})

    # ---------- routes ----------
    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/auth/token")
    def login(body: LoginIn, session=Depends(get_session)):
        user = services.authenticate(session, body.username, body.password)
        if user is None:
            raise HTTPException(401, "invalid credentials")
        token = create_token(settings.jwt_secret, user.username, user.role, settings.jwt_ttl_minutes)
        return {"access_token": token, "token_type": "bearer", "role": user.role}

    @app.post("/contractors", status_code=201)
    def create_contractor(body: ContractorIn, actor=Depends(require("admin")), session=Depends(get_session)):
        c = services.create_contractor(session, actor, **body.model_dump())
        return contractor_out(c)

    @app.get("/contractors")
    def list_contractors(actor=Depends(require("viewer")), session=Depends(get_session)):
        return [contractor_out(c) for c in services.list_contractors(session)]

    @app.post("/invoices", status_code=201)
    def submit_invoice(body: InvoiceIn, response: Response,
                       idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key", max_length=128),
                       actor=Depends(require("finance")), session=Depends(get_session)):
        invoice, created = services.submit_invoice(
            session, actor, body.contractor_id, body.number, body.amount, body.currency,
            body.description, idempotency_key)
        if not created:
            response.status_code = 200                          # replayed request, nothing new created
        return invoice_out(session, invoice.id)

    @app.get("/invoices")
    def list_invoices(status: Optional[Status] = None, country: Optional[str] = Query(None, max_length=2),
                      currency: Optional[str] = Query(None, max_length=3),
                      contractor_name: Optional[str] = Query(None, max_length=100),
                      flagged_only: bool = False, limit: int = Query(25, ge=1, le=100),
                      offset: int = Query(0, ge=0),
                      actor=Depends(require("viewer")), session=Depends(get_session)):
        rows = services.list_invoices(
            session, status=status.value if status else None, contractor_name=contractor_name,
            country=country, currency=currency, flagged_only=flagged_only, limit=limit, offset=offset)
        rates = services.load_rates(session)
        return [services.invoice_view(i, c, rates) for i, c in rows]

    @app.get("/invoices/{invoice_id}")
    def get_invoice(invoice_id: UUID, actor=Depends(require("viewer")), session=Depends(get_session)):
        return invoice_out(session, invoice_id)

    def decision_route(path, target):
        @app.post(f"/invoices/{{invoice_id}}/{path}", name=f"invoice_{path}")
        def decide(invoice_id: UUID, body: Optional[DecisionIn] = None,
                   actor=Depends(require("finance")), session=Depends(get_session)):
            services.decide_invoice(session, actor, invoice_id, target, body.note if body else None)
            return invoice_out(session, invoice_id)

    decision_route("approve", Status.APPROVED)
    decision_route("reject", Status.REJECTED)
    decision_route("pay", Status.PAID)

    @app.get("/reports/spend")
    def spend(group_by: str = "currency", since_days: Optional[int] = Query(None, ge=1, le=365),
              actor=Depends(require("viewer")), session=Depends(get_session)):
        return services.spend_report(session, group_by, since_days)

    @app.post("/copilot/ask")
    def ask_copilot(body: CopilotIn, actor=Depends(require("finance")), session=Depends(get_session)):
        used = services.copilot_tokens_used_today(session, actor.username)
        if used >= settings.copilot_daily_token_budget:
            raise BudgetExceeded("daily copilot token budget reached")
        llm = llm_factory(settings)

        def log_tool_call(call):                                # committed immediately so it survives a later failure
            services.audit(session, actor, "copilot.tool_call", "tool", call.name,
                           {"args": call.args, "ok": call.ok, "truncated": call.truncated})
            session.commit()

        copilot = Copilot(
            llm, build_registry(session),
            Pricing(settings.price_input_per_mtok, settings.price_output_per_mtok), Limits(),
            on_tool_call=log_tool_call)
        result = copilot.ask(body.question)
        services.record_agent_run(session, actor, body.question, result)
        return {
            "answer": result.answer, "truncated": result.truncated, "iterations": result.iterations,
            "tool_calls": [{"name": c.name, "args": c.args, "ok": c.ok} for c in result.tool_calls],
            "usage": {"input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
                      "cost_usd": str(result.cost_usd)},
        }

    # ---------- helpers ----------
    def contractor_out(c):
        return {"id": str(c.id), "name": c.name, "email": c.email, "country": c.country,
                "payout_currency": c.payout_currency}

    def invoice_out(session, invoice_id):
        invoice, contractor = services.get_invoice(session, invoice_id)
        return services.invoice_view(invoice, contractor, services.load_rates(session))

    return app
