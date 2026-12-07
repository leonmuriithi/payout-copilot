# Payout Copilot

**A contractor-payments backend with an AI finance copilot.**

Finance teams submit and approve contractor invoices in many currencies. The API keeps the money exact, flags suspicious invoices with explainable rules, and lets staff ask questions in plain English through a Claude-powered, **read-only** copilot with hard limits on steps, tokens and cost.

![CI](https://github.com/leonmuriithi/payout-copilot/actions/workflows/ci.yml/badge.svg)

> **Status: portfolio project.** Exchange rates are static demo values, and there is no real payment rail. See [Limitations](#limitations).

## Highlights

- **Exact money.** Integer minor units plus an ISO currency, `Decimal` conversion with banker's rounding, per-currency decimal places (JPY 0, KWD 3). No floats anywhere near money, and excess decimals are rejected rather than silently rounded.
- **PostgreSQL with SQLAlchemy 2.0 and Alembic.** Typed models, explicit indexes, a migration checked against the models in CI (`alembic check`), and row locking so two approvers cannot both approve the same invoice.
- **Safe retries.** `Idempotency-Key` support: replaying a request returns the original invoice, and reusing a key with a different payload is a `409`.
- **Explainable anomaly flags.** Duplicate number, duplicate amount, amount spike, currency mismatch, new contractor with a large invoice. Every flag says why.
- **An AI agent built with guardrails.** Tool use via the Anthropic Messages API, read-only tools, validated arguments, step and token caps, untrusted-text labelling, per-user daily token budgets, cost tracking and an audit trail.
- **Security basics.** JWT with roles (admin / finance / viewer), PBKDF2 password hashing, constant-time login checks, `alg: none` tokens rejected, parameterised queries, LIKE-wildcard escaping.

## Architecture

```mermaid
graph LR
    U[Client] -->|JWT| API[FastAPI]
    API --> S[Services]
    S --> D[Domain rules<br/>money, state machine, anomalies]
    S --> DB[(PostgreSQL)]
    API -->|/copilot/ask| C[Copilot loop]
    C <-->|Messages API| LLM[Claude]
    C -->|read-only tools| T[Tool registry]
    T --> S
    C --> A[(agent_runs + audit_log)]
```

The domain and agent packages contain no web-framework or database imports, so the business rules and the agent loop are tested in milliseconds with no services running.

## Quick start

Requires Docker with Compose. The copilot needs an Anthropic API key; everything else works without one.

```bash
cp .env.example .env            # add ANTHROPIC_API_KEY to enable the copilot
docker compose up -d --build    # PostgreSQL, migrations, demo data, API on :8000
```

Interactive API docs: http://localhost:8000/docs. Demo users `admin`, `finance` and `viewer` all use the password in `SEED_PASSWORD` (default `change-me-demo`).

```bash
TOKEN=$(curl -s localhost:8000/auth/token -H 'Content-Type: application/json' \
  -d '{"username":"finance","password":"change-me-demo"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# invoices the anomaly rules flagged
curl -s "localhost:8000/invoices?flagged_only=true" -H "Authorization: Bearer $TOKEN"

# spend by currency, in USD
curl -s "localhost:8000/reports/spend?group_by=currency" -H "Authorization: Bearer $TOKEN"

# ask the copilot
curl -s localhost:8000/copilot/ask -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"Which invoices are flagged and why?"}'
```

The seed data contains deliberate anomalies (a duplicate amount, a 4x spike, a currency mismatch, a repeated invoice number, and a large invoice from a brand-new contractor) so there is something to find. One invoice description also contains a prompt-injection attempt, which the copilot receives labelled as untrusted data.

### Without Docker

```bash
pip install -r requirements-dev.txt
DATABASE_URL=sqlite:///./dev.db alembic upgrade head
DATABASE_URL=sqlite:///./dev.db python -m app.seed
DATABASE_URL=sqlite:///./dev.db uvicorn app.main:create_app --factory --reload
```

## API

| Method and path | Role | Purpose |
|---|---|---|
| `POST /auth/token` | public | Exchange username and password for a JWT |
| `POST /contractors`, `GET /contractors` | admin / viewer | Manage contractors |
| `POST /invoices` | finance | Submit an invoice (amount is a decimal string; optional `Idempotency-Key`) |
| `GET /invoices`, `GET /invoices/{id}` | viewer | List with filters, or fetch one |
| `POST /invoices/{id}/approve \| reject \| pay` | finance (admin to approve a flagged invoice) | Move an invoice through its lifecycle |
| `GET /reports/spend` | viewer | USD totals grouped by currency, country, status or contractor |
| `POST /copilot/ask` | finance | Ask the AI copilot a question |
| `GET /health` | public | Liveness |

Status codes: `401` no or bad token, `403` wrong role, `404` not found, `409` illegal state change or idempotency clash, `422` invalid input, `429` copilot budget used, `502` model unavailable, `503` copilot not configured.

## The AI copilot

The copilot runs a standard tool-use loop: the model decides which tool to call, the server executes it, and the result goes back to the model until it can answer.

| Tool | What it does |
|---|---|
| `search_invoices` | Filter by status, contractor, country, currency, minimum USD value |
| `list_flagged_invoices` | Invoices the anomaly rules flagged, with reasons |
| `contractor_summary` | Counts by status, total and average in USD |
| `spend_summary` | USD totals grouped by currency, country, status or contractor |

**Guardrails**

| Risk | Control |
|---|---|
| Model changes data | Tools are read-only. Registering a write tool raises unless explicitly allowed, and a test asserts no approve or pay tool exists |
| Prompt injection via invoice text | Descriptions are capped, stripped of control characters and tag-spoofing, and wrapped in `<untrusted_data>`. The system prompt says to treat them as data. Read-only tools mean even a successful injection cannot change anything |
| Model does bad arithmetic | Tools return amounts already converted by the server; the prompt forbids the model from calculating |
| Bad tool arguments | Every call is validated against its schema before the handler runs. Errors go back to the model, not the user |
| Tool failure | Exceptions are contained and the error text is not leaked |
| Runaway loops and cost | Step cap, per-question token budget, per-call output cap, and a per-user daily token budget (`429` when used up) |
| Huge results | Tool output is truncated with a marker telling the model to narrow the query |
| Accountability | Every tool call is written to `audit_log`; every question to `agent_runs` with tokens, cost and steps |

Cost is computed from token usage and configurable prices (`PRICE_INPUT_PER_MTOK`, `PRICE_OUTPUT_PER_MTOK`). The defaults are illustrative, so set them from the provider's current price list. The model is set by `ANTHROPIC_MODEL`.

The Anthropic SDK sits behind a small `LLMClient` interface. The agent loop is tested with a scripted fake model, and the adapter is tested against a fake SDK client.

## Data model

`users`, `contractors`, `invoices`, `exchange_rates`, `audit_log`, `agent_runs`.

- Invoice amounts are `BIGINT` minor units with a currency code. Rates are `NUMERIC(20,10)`.
- Invoice numbers are intentionally **not unique**: a duplicate is flagged for a person to review, not rejected by the database.
- Indexes support the real queries: `(status, submitted_at)`, `(contractor_id, number)`, `(username, at)` for budget checks.

## Anomaly rules

| Flag | Fires when |
|---|---|
| `DUPLICATE_NUMBER` | Same invoice number already submitted by this contractor |
| `DUPLICATE_AMOUNT` | Same amount and currency within 30 days |
| `AMOUNT_SPIKE` | More than 3x the contractor's median (needs 3+ prior invoices), compared in USD |
| `CURRENCY_MISMATCH` | Invoice currency differs from the contractor's payout currency |
| `NEW_CONTRACTOR_LARGE` | Contractor is under 7 days old and the invoice is at least 2,000 USD |
| `NO_FX_RATE` | No exchange rate available, so USD-based checks were skipped |

Flagged invoices need an admin to approve them. Thresholds are parameters in `app/domain/anomaly.py`.

## Testing

```bash
make install
make test        # python -m unittest discover -s tests -t . -v
```

108 tests. Domain, agent, security and adapter tests need no database or network. Database and API tests run against in-memory SQLite by default, and against PostgreSQL in CI (`TEST_DATABASE_URL`). CI also applies the Alembic migration to an empty PostgreSQL database and runs `alembic check` to confirm it matches the models.

| Area | Covered |
|---|---|
| Money | Parsing, per-currency exponents, rejected inputs, banker's rounding, conversion, missing rates |
| Rules | Each anomaly flag, no false flags on normal history, state machine, role hierarchy |
| Agent | Direct answers, tool round trips, unknown tools, invalid arguments, handler failures, step and token limits, truncation, audit callback |
| Guardrails | Wrapper cannot be broken out of, control characters stripped, write tools refused |
| Security | Password hashing, JWT expiry, tampering, wrong secret, `alg: none` |
| Services | Idempotency replay and clash, duplicate flagging, role-gated approvals, filters, USD reports, wildcard escaping, token accounting |
| API | Auth, role checks, validation, workflow, copilot budget, outage and unconfigured cases, injected text arriving labelled |

## Limitations

- Exchange rates are static demo data. A real system would sync them from a rates provider and store historical rates per invoice date.
- Reports aggregate in Python for clarity; at scale they would move to SQL aggregation.
- Single-currency payout, no real payment rail, no multi-tenancy.
- Login is a simple username and password demo; production would use SSO or an identity provider, refresh tokens and rate limiting.
- Prompt-injection defences reduce risk but are not a guarantee. The main protection is that the copilot cannot write anything.
- Dependencies use minimum versions. Pin them (for example with `pip-compile`) once the build is green.

## Project layout

```
app/domain/    Money, invoice lifecycle, anomaly rules (pure Python)
app/agent/     Tool registry, guardrails, pricing, Anthropic adapter, copilot loop (pure Python)
app/           FastAPI app, SQLAlchemy models, services, copilot tool wiring, seed data
migrations/    Alembic migration
tests/         Unit, database and API tests
```

---

Built by [Leon Muriithi](https://github.com/leonmuriithi). MIT licensed.
