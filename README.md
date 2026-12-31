# Community Bridge — Emergency Assistance Funding

Imagine a local nonprofit helping families cover urgent rent, utility bills, or bus passes out of limited grant funds. When everything lives in spreadsheets, mistakes happen fast: two managers accidentally approve more than a grant holds, a retry pays the same bill twice, someone uses the wrong account, or one organization peeks at another's records.

**Community Bridge** solves that problem. It is a backend service built with **Python 3.12**, **FastMCP**, **FastAPI**, **SQLAlchemy**, and **PostgreSQL 16** that manages emergency assistance requests safely—whether an AI assistant drives it over **MCP (`stdio`)** or you explore it directly through a **REST API and Swagger UI**.

---

## How to Read This Guide

- **Just want to see what it does?** Read [How It Works](#how-it-works) and run Option 1 in [Run It Your Way](#run-it-your-way).
- **Want to click around in a browser?** Jump to [Setup](#getting-set-up) and then open Swagger UI + pgAdmin (Option 2).
- **Connecting Claude Desktop, Cursor, VS Code, or MCP Inspector?** Go straight to Option 3 under [Run It Your Way](#run-it-your-way).
- **Reviewing the engineering decisions?** Check [What Keeps Things Safe](#what-keeps-things-safe), [Project Map](#project-map), and the linked specs at the bottom.

---

## How It Works

The project models independent nonprofits sharing one database without ever seeing each other's data. Out of the box, the seed script sets up two nonprofits:

1. **Community Bridge** (`id = 1`) — two grants totaling `$12,500.00` and three participants.
2. **Harborview Family Aid** (`id = 2`) — one grant of `$5,000.00`, two participants, and one pre-approved `$400.00` request (`id = 1`) so you can immediately verify cross-organization isolation.

### Three People, Three Clear Jobs

Every action is tied to a real staff record in PostgreSQL, and each staff member has exactly one role:

- **Case Worker (`case_worker_1`, `case_worker_2`)** — looks up participants and funds, and submits new `Pending` requests. Cannot approve, reject, or pay.
- **Program Manager (`program_manager_1`, `program_manager_2`)** — reviews `Pending` requests and approves or rejects them. Cannot create or pay.
- **Finance Staff (`finance_staff_1`, `finance_staff_2`)** — records a simulated full-amount payment once for an `Approved` request. Cannot create, approve, or reject.

Everyone can read requests, participants, funds, funding summaries, and audit events—**but only inside their own nonprofit**.

### A Quick Walkthrough With Real Numbers

Picture **Housing Stability Grant** (`fund_id = 1`) starting with **`$10,000.00`**:

| Step | What happens | Who does it | Request status | Committed | Paid | Still available |
| :--- | :--- | :--- | :--- | ---: | ---: | ---: |
| 1 | Submit a `$300.00` rent request | `case_worker_1` | `Pending` | `$0.00` | `$0.00` | `$10,000.00` |
| 2 | Approve that request | `program_manager_1` | `Approved` | `$300.00` | `$0.00` | `$9,700.00` |
| 3 | Record the simulated payment | `finance_staff_1` | `Paid` | `$0.00` | `$300.00` | `$9,700.00` |
| 4 | Submit a `$9,800.00` request | `case_worker_1` | `Pending` | `$0.00` | `$300.00` | `$9,700.00` |
| 5 | Try to approve `$9,800.00` | `program_manager_1` | Still `Pending` *(blocked)* | `$0.00` | `$300.00` | `$9,700.00` |

Two subtle details make this whole model click:
1. **Submitting a request does not lock up money.** You can even submit a `$9,800.00` request when only `$9,700.00` is left—the balance check happens at approval time.
2. **Paying a request does not deduct money twice.** It simply shifts the amount from **committed** to **paid**, so `available` stays `$9,700.00`.

### Request Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Pending : create_request (case_worker)
    Pending --> Approved : approve_request (program_manager)
    Approved --> Approved : approve_request again (safe no-op)
    Pending --> Rejected : reject_request (program_manager)
    Approved --> Paid : record_payment (finance_staff)
    Rejected --> [*]
    Paid --> [*]
```

Requests are immutable once submitted—there is no edit tool or endpoint. If a case worker makes a mistake or a request is rejected, they submit a new one.

---

## What Keeps Things Safe

A quick tour of the engineering guardrails baked into the app:

- **Exact dollars, never floats.** Every amount is stored as PostgreSQL `NUMERIC(12, 2)` and handled in Python as `Decimal("0.01")`. Floats, booleans, zero, negative numbers, values over `$1,000,000.00`, and anything past two decimal places are rejected cleanly (for example, `"0.00"` responds with `"Amount must be greater than zero."`).
- **Live derived balances.** We never store a mutable "remaining balance" column that could drift out of sync. Balances are calculated straight from `funds`, `Approved` requests, and `payments`, so `committed + paid + available` always equals `allocated`.
- **No overspending under race conditions.** Approving and paying run inside ACID transactions with PostgreSQL row-level locks (`SELECT ... FOR UPDATE`) on both the request and the fund. If two managers approve `$2,000.00` each from a `$2,500.00` fund at the exact same moment, one succeeds and the other gets `INSUFFICIENT_FUNDS`.
- **Duplicate protection without client guesswork.**
  - On `create_request`, the server builds a deterministic SHA-256 fingerprint (`req-<sha256[:32]>`) from the nonprofit, participant, fund, category, normalized purpose, and amount. Clients cannot pass their own `idempotency_key` (`422 VALIDATION_ERROR` if they try). Sending the exact same request twice returns `409 REQUEST_ALREADY_EXISTS` with the existing request ID.
  - Calling `approve_request` on an already-`Approved` request is safe to repeat—it returns the current request and fund summary without reserving money again or adding a duplicate audit row.
  - `payments` has a `UNIQUE(request_id)` database constraint, so a second payment attempt always fails with `409 PAYMENT_ALREADY_RECORDED`.
- **Strict tenant isolation & honest errors.** Every repository query filters by `nonprofit_id`. If someone tries to look up or mutate another nonprofit's record, the API returns `404 NOT_FOUND` so it never confirms whether that ID even exists.
- **Server-side identity only.** Whether using fixture mode (`STAFF_ID` / `X-Staff-Id`) or opt-in JWT mode (`AUTH_MODE=jwt` on FastAPI), roles and nonprofit membership come strictly from the `staff` table in PostgreSQL. Forged JWT claims or injected `role` / `nonprofit_id` arguments are ignored or rejected.
- **Clean audit trail.** Every committed create, approval, rejection, and payment writes an immutable row to `audit_events` inside the **same database transaction**. If an action rolls back, no stray audit entry is left behind.
- **One shared core.** Both the FastMCP server (`app/mcp/`) and FastAPI (`app/main.py`) are thin wrappers over `FundingService`. In fact, `app/mcp/` has zero SQLAlchemy or database imports.

---

## Architecture at a Glance

```mermaid
flowchart TD
    MCP["MCP Client / AI Assistant\n(stdio JSON-RPC)"] <--> FastMCP["FastMCP Server\napp/mcp/ (12 tools)"]
    HTTP["Browser / curl / Swagger UI\n(HTTP JSON)"] <--> FastAPI["FastAPI App\napp/main.py (14 routes)"]

    FastMCP --> Shared["Shared Error Translator, Schemas & Auth\napp/error_handler.py · app/schemas/ · app/auth/"]
    FastAPI --> Shared
    Shared --> Services["Business Services\nFundingService → Directory · Request · Payment · Audit"]
    Services --> Repos["Tenant-Scoped Repositories\napp/repositories/ (SELECT ... FOR UPDATE)"]
    Repos --> PG[("PostgreSQL 16\n7 tables · NUMERIC(12,2)")]
```

Notice how all logs from `app/config.py` go strictly to `stderr`, and FastMCP starts with `show_banner=False`. That keeps `stdout` spotless for MCP JSON-RPC messages.

---

## Getting Set Up

You only need **Python 3.12** and **Docker** (for PostgreSQL 16 and pgAdmin 4). If you already have PostgreSQL 16 running somewhere else, just point `DATABASE_URL` in `.env` to it.

### 1. Create your `.env` file

Copy the template and replace the placeholder passwords with whatever local values you like:

```powershell
# Windows (PowerShell)
Copy-Item .env.example .env
```

```bash
# macOS / Linux
cp .env.example .env
```

*(There are no hardcoded passwords in the source code—`app/config.py` loads `.env` once with `override=False`, so explicit shell variables always win.)*

### 2. Start PostgreSQL 16 (and pgAdmin 4)

```bash
docker compose up -d --wait
```

- **PostgreSQL 16** listens on `127.0.0.1:5432` (database `community_bridge`).
- **pgAdmin 4** runs at `http://localhost:5050` with the server already registered from `docker/pgadmin-servers.json`. Sign in using `PGADMIN_DEFAULT_EMAIL` and `PGADMIN_DEFAULT_PASSWORD` from your `.env`.

### 3. Install Python dependencies

Use whichever tool you prefer:

**With `uv`:**
```powershell
# Windows (PowerShell)
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

```bash
# macOS / Linux
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

**With standard `venv` + `pip`:**
```powershell
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

```bash
# macOS / Linux
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 4. Seed the database

```powershell
# Windows (PowerShell)
.\.venv\Scripts\python.exe -m scripts.seed_reset
```

```bash
# macOS / Linux
.venv/bin/python -m scripts.seed_reset
```

You can re-run `scripts.seed_reset` anytime you want a clean slate—it drops and recreates all 7 tables and reloads the deterministic demo data:

| Staff Code (`STAFF_ID` / `X-Staff-Id`) | Name | Role | Nonprofit |
| :--- | :--- | :--- | :--- |
| `case_worker_1` | Maya Patel | `case_worker` | `1` — Community Bridge |
| `program_manager_1` | Jordan Lee | `program_manager` | `1` — Community Bridge |
| `finance_staff_1` | Samira Chen | `finance_staff` | `1` — Community Bridge |
| `case_worker_2` | Priya Nair | `case_worker` | `2` — Harborview Family Aid |
| `program_manager_2` | Carlos Diaz | `program_manager` | `2` — Harborview Family Aid |
| `finance_staff_2` | Hannah Kim | `finance_staff` | `2` — Harborview Family Aid |

*(Heads up: raw numbers like `"1"` or unknown codes return `401 IDENTITY_UNKNOWN`.)*

---

## Run It Your Way

Pick whichever workflow feels most natural for what you are trying to do.

### Option 1: Watch the Full Story Automatically (No LLM Needed)

The demo script spins up the real `stdio` FastMCP server across multiple staff accounts and walks through **11 scenarios**—tool discovery, bad identities, validation errors, duplicate prevention, RBAC denials, cross-tenant blocks, approval, idempotent replay, payment, rejection, `$9,800` vs `$9,700` insufficient funds, and the final audit trail:

```powershell
# Windows (PowerShell)
.\.venv\Scripts\python.exe -m scripts.demo
```

```bash
# macOS / Linux
.venv/bin/python -m scripts.demo
```

When everything passes, you will see `=== ALL DEMO CASES PASSED ===`. *(It resets the database first, so only run it against local dev/test data.)*

### Option 2: Click Around in Swagger UI (FastAPI)

Start the HTTP server:

```powershell
# Windows (PowerShell)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

```bash
# macOS / Linux
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open **`http://127.0.0.1:8000/docs`**:
1. Click **Authorize** at the top right.
2. Enter a `staff_code` such as `case_worker_1` under **`StaffIdentityHeader` (`X-Staff-Id`)**.
3. Try `GET /whoami`, `GET /participants`, `GET /funds`, and `POST /requests`.
4. Switch **Authorize** to `program_manager_1` to approve or reject, then to `finance_staff_1` to record payment.

Prefer `curl`? Here is a quick example:

```bash
curl -X POST http://127.0.0.1:8000/requests \
  -H "Content-Type: application/json" \
  -H "X-Staff-Id: case_worker_1" \
  -d '{"participant_id":1,"fund_id":1,"category":"rent","purpose":"Emergency rent help","amount_usd":"300.00"}'
```

*(Using Windows PowerShell 5.1 with `curl.exe`? PowerShell strips inner double quotes, so pipe the JSON instead—see [Troubleshooting](#troubleshooting).)*

### Option 3: Connect an MCP Client (`stdio`)

**Start the server directly** (useful for sanity checks):
```powershell
# Windows (PowerShell)
$env:STAFF_ID="case_worker_1"
.\.venv\Scripts\python.exe -m app.mcp.server
```

```bash
# macOS / Linux
STAFF_ID=case_worker_1 .venv/bin/python -m app.mcp.server
```

**Explore interactively with MCP Inspector:**
```powershell
npx @modelcontextprotocol/inspector -e STAFF_ID=case_worker_1 .\.venv\Scripts\python.exe -m app.mcp.server
```

**Add to Claude Desktop, Cursor, or VS Code:**
```json
{
  "mcpServers": {
    "community-bridge-funding": {
      "command": "D:\\Community Funding Management\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp.server"],
      "cwd": "D:\\Community Funding Management",
      "env": {
        "STAFF_ID": "case_worker_1",
        "PYTHONUNBUFFERED": "1"
      }
    }
  }
}
```

On macOS/Linux, point `command` to `/path/to/repo/.venv/bin/python` and update `cwd`. Change `STAFF_ID` (or register separate server entries) to act as `program_manager_1` or `finance_staff_1`.

### Option 4: Run Tests, Lint & Type Checks

With PostgreSQL running (`docker compose up -d --wait`), `pytest` automatically creates and resets a separate `<db_name>_test` database (or whatever you put in `TEST_DATABASE_URL`):

```powershell
# Full suite (45 tests: service, concurrency, API, JWT, and real stdio MCP E2E)
.\.venv\Scripts\pytest.exe -v

# Individual modules
.\.venv\Scripts\pytest.exe tests/test_service.py -v
.\.venv\Scripts\pytest.exe tests/test_api.py -v
.\.venv\Scripts\pytest.exe tests/test_jwt_auth.py -v
.\.venv\Scripts\pytest.exe tests/test_mcp_e2e.py -v

# Coverage, linting, formatting, and static types
.\.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\mypy.exe app
```

> **Verification note:** In the latest `2026-12-31` check, `ruff check .`, `ruff format --check .` (`56 files already formatted`), and `mypy app` (`42 source files` clean) all passed. Running `pytest -v` without PostgreSQL started reports `25 passed, 20 errors` (connection refused on `127.0.0.1:5432`). A prior full run against live PostgreSQL 16 recorded in [docs/TRACEABILITY.md](docs/TRACEABILITY.md) (`2026-12-30`) passed **`45/45`** tests and completed `scripts/demo.py` cleanly.

---

## Quick Reference: Tools & Endpoints

Both surfaces expose the same capabilities—the only difference is that `/health` and `/whoami` are HTTP helpers only (there is **no** `whoami` MCP tool).

### 12 MCP Tools (`app/mcp/tools.py`)

| Tool | Who can call it | What it does | Key inputs |
| :--- | :--- | :--- | :--- |
| `create_request` | `case_worker` | Creates a `Pending` request (no money reserved; auto-derives `idempotency_key`) | `participant_id`, `fund_id`, `category`, `purpose`, `amount_usd` |
| `approve_request` | `program_manager` | Atomically reserves full amount (safe/idempotent if already `Approved`) | `request_id` |
| `reject_request` | `program_manager` | Rejects a `Pending` request without touching balances | `request_id`, `reason?` |
| `record_payment` | `finance_staff` | Records full simulated payment once (`committed` → `paid`) | `request_id`, `reference_code?` |
| `get_request` | All roles | Fetches one request plus its payment record if paid | `request_id` |
| `list_requests` | All roles | Lists requests in your nonprofit with optional filters | `status?`, `fund_id?`, `participant_id?` |
| `get_participant` | All roles | Fetches one participant in your nonprofit | `participant_id` |
| `list_participants` | All roles | Lists or searches participants (`full_name` / `external_ref`) | `query?` |
| `get_fund` | All roles | Fetches one fund and its live USD balances | `fund_id` |
| `list_funds` | All roles | Lists all funds and live USD balances in your nonprofit | *(none)* |
| `get_fund_summary` | All roles | Aggregated `allocated`, `committed`, `paid`, and `available` totals | `fund_id?` |
| `list_audit_events` | All roles | Reads immutable audit events (newest first) | `request_id?`, `action?`, `limit=50` *(1–200)* |

### 14 FastAPI Endpoints (`app/main.py`)

| Method | Path | Who can call it | Matches MCP tool |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | *(HTTP only)* |
| `GET` | `/whoami` | All roles | *(HTTP only)* |
| `POST` | `/requests` | `case_worker` | `create_request` |
| `GET` | `/requests` | All roles | `list_requests` |
| `GET` | `/requests/{request_id}` | All roles | `get_request` |
| `POST` | `/requests/{request_id}/approve` | `program_manager` | `approve_request` |
| `POST` | `/requests/{request_id}/reject` | `program_manager` | `reject_request` |
| `POST` | `/requests/{request_id}/pay` | `finance_staff` | `record_payment` |
| `GET` | `/participants` | All roles | `list_participants` |
| `GET` | `/participants/{participant_id}` | All roles | `get_participant` |
| `GET` | `/funds` | All roles | `list_funds` |
| `GET` | `/funds/{fund_id}` | All roles | `get_fund` |
| `GET` | `/funding-summary` | All roles | `get_fund_summary` |
| `GET` | `/audit-events` | All roles | `list_audit_events` |

---

## Environment Variables (`.env.example`)

| Variable | Required? | Default | What it does |
| :--- | :---: | :--- | :--- |
| `DATABASE_URL` | **Yes** | — | PostgreSQL connection URL (`postgresql+psycopg://...`). Non-PostgreSQL URLs are rejected. |
| `TEST_DATABASE_URL` | No | `<db_name>_test` | Dedicated database used by `pytest`. |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | No | `5` / `10` | SQLAlchemy connection pool sizing. |
| `POSTGRES_PASSWORD` | Yes (Docker) | — | Password for the local PostgreSQL 16 container. |
| `PGADMIN_DEFAULT_EMAIL` / `PGADMIN_DEFAULT_PASSWORD` | Yes (Docker) | — | Login credentials for local pgAdmin 4 (`http://localhost:5050`). |
| `AUTH_MODE` | No | `fixture` | `fixture` (default) or `jwt` (opt-in Bearer JWT for FastAPI only). |
| `STAFF_ID` | Yes (MCP) | — | Staff code identity for the `stdio` MCP server (e.g., `case_worker_1`). |
| `JWT_ALGORITHM` | If `jwt` | `HS256` | Signing algorithm (`HS*` uses `JWT_SECRET`; asymmetric uses `JWT_PUBLIC_KEY`). |
| `JWT_SECRET` / `JWT_PUBLIC_KEY` | If `jwt` | — | Verification key matching `JWT_ALGORITHM`. |
| `JWT_ISSUER` / `JWT_AUDIENCE` | No | — | Optional expected `iss` / `aud` claims. |
| `API_HOST` / `API_PORT` | No | `127.0.0.1` / `8000` | Configured host/port values (pass explicitly to `uvicorn`). |
| `LOG_LEVEL` | No | `INFO` | Logging level for `stderr` output. |

> Never commit `.env` or real credentials. All CLI scripts mask the database password before printing URLs.

---

## Consistent Error Responses

Both MCP and FastAPI pass every error through `app/error_handler.py` and return the same JSON shape—no raw tracebacks, no SQL leaks:

```json
{
  "success": false,
  "error": {
    "code": "INSUFFICIENT_FUNDS",
    "message": "Fund 'Housing Stability Grant' has $9,700.00 available; request requires $9,800.00.",
    "details": {
      "request_id": 5,
      "fund_id": 1,
      "available_usd": "$9,700.00",
      "requested_usd": "$9,800.00"
    }
  }
}
```

Common codes you may see: `IDENTITY_MISSING` (`401`), `IDENTITY_UNKNOWN` (`401`), `INVALID_TOKEN` (`401`), `FORBIDDEN_ROLE` (`403`), `NOT_FOUND` (`404`), `METHOD_NOT_ALLOWED` (`405`), `INVALID_STATE_TRANSITION` (`409`), `INSUFFICIENT_FUNDS` (`409`), `PAYMENT_ALREADY_RECORDED` (`409`), `REQUEST_ALREADY_EXISTS` (`409`), `VALIDATION_ERROR` (`422`), `AUTH_CONFIG_ERROR` (`500`), and `INTERNAL_ERROR` (`500`).

---

## Project Map

```text
app/
├── config.py          # Loads .env once, typed Settings, stderr-only logging
├── error_handler.py   # Shared JSON error translator for FastMCP & FastAPI
├── main.py            # FastAPI app (14 routes, Swagger auth & 8 OpenAPI tags)
├── auth/              # staff_code resolution, role guards, opt-in JWT, error types
├── database/          # PostgreSQL engine, begin_transaction(), deterministic seed data
├── mcp/               # FastMCP stdio server & 12 tools (zero DB imports)
├── models/            # 7 SQLAlchemy tables (one entity per file, NUMERIC(12,2) USD)
├── repositories/      # Staff lookup + tenant-scoped queries with FOR UPDATE locking
├── schemas/           # Strict Pydantic v2 inputs/outputs (extra="forbid")
└── services/          # Directory, Request, Payment, Audit, FundingService facade, runner
docker/                # Pre-registered pgAdmin 4 server config
docs/                  # TRACEABILITY.md & AI_WORKFLOW.md
scripts/               # seed_reset.py (DB reset) & demo.py (11-group MCP walkthrough)
tests/                 # conftest.py, test_service, test_api, test_jwt_auth, test_mcp_e2e
.hash/specs/           # Structured specification (requirements, design, tasks, meta)
docker-compose.yml     # PostgreSQL 16 + pgAdmin 4
```

---

## Troubleshooting

- **PostgreSQL won't connect / tests error during setup:** Make sure Docker is running, then run `docker compose up -d --wait` and check `docker compose ps`. Verify `DATABASE_URL` in `.env` uses the same `POSTGRES_PASSWORD`.
- **Getting `IDENTITY_UNKNOWN`:** Use one of the 6 seeded `staff_code` strings (`case_worker_1`, `program_manager_1`, `finance_staff_1`, `case_worker_2`, `program_manager_2`, `finance_staff_2`), not a raw number like `"1"`. If the database is empty, run `python -m scripts.seed_reset`.
- **JSON errors with `curl.exe` on Windows PowerShell 5.1:** PowerShell 5.1 strips inner quotes from `'{"a":"b"}'`. Pipe the JSON instead:
  ```powershell
  '{"participant_id":1,"fund_id":1,"category":"rent","purpose":"Rent help","amount_usd":"300.00"}' | curl.exe -X POST -H "X-Staff-Id: case_worker_1" -H "Content-Type: application/json" -d "@-" http://127.0.0.1:8000/requests
  ```
- **Need to start over cleanly?** Run `.\.venv\Scripts\python.exe -m scripts.seed_reset` (development/testing only—it drops and recreates all tables).

---

## Good to Know & Where to Go Next

This repo is intentionally scoped as a local, clean, single-currency (`USD`) backend—no frontend UI, no real payment processor, no Alembic migrations yet (`seed_reset` recreates tables), no pagination on non-audit list queries, and `AUTH_MODE=jwt` applies to FastAPI only (local `stdio` MCP uses `STAFF_ID`).

For deeper context, check out:
- [SPECIFICATION.md](SPECIFICATION.md) — original project spec and revision history
- [.hash/specs/community-bridge-funding/requirements.md](.hash/specs/community-bridge-funding/requirements.md), [design.md](.hash/specs/community-bridge-funding/design.md), and [tasks.md](.hash/specs/community-bridge-funding/tasks.md) — structured requirements, diagrams, open architectural questions, and task tracking
- [docs/TRACEABILITY.md](docs/TRACEABILITY.md) — requirement-to-code and test mapping
- [docs/AI_WORKFLOW.md](docs/AI_WORKFLOW.md) — development workflow notes, limitations, and deferred work
