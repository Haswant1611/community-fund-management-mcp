# Community Bridge — Emergency Assistance Funding MCP Server

A headless Model Context Protocol (MCP) server built with **FastMCP** (`fastmcp==4.2.12`), **FastAPI**, **SQLAlchemy**, and **PostgreSQL 16** that enables nonprofit organizations to manage emergency assistance requests, reserve grant funding atomically, record simulated payments, and inspect append-only audit trails through MCP-compatible AI assistants and clients.

## Overview

This system provides a headless MCP server (plus an optional FastAPI HTTP adapter sharing the exact same service layer) for nonprofit staff to:
- Submit assistance requests for existing participants needing emergency funding (with automatic server-derived `idempotency_key` deduplication — never passed in the request body)
- Approve or reject pending requests based on available grant funding (with idempotent `approve_request` replay)
- Record simulated full-amount payments for approved requests
- Track fund allocation, committed, paid, and available amounts in exact USD (`NUMERIC(12, 2)` in PostgreSQL / `Decimal` in Python)
- Query requests, participants, funds, summaries, and immutable audit events

The server implements role-based access control for three staff roles (`case_worker`, `program_manager`, `finance_staff`) and enforces strict multi-tenant data isolation between nonprofit organizations.

## Features

- **Multi-tenant data isolation**: Complete data separation between nonprofit organizations (cross-tenant access returns `NOT_FOUND`)
- **Role-based authorization**: Three staff roles resolved strictly on the server from `staff.staff_code` (`<role>_<nonprofit_id>`)
- **Auto-increment integer IDs**: Clean sequential `INTEGER` primary and foreign keys (`1, 2, 3...`) across all 7 tables
- **Atomic budget reservations**: Prevents fund overspending using PostgreSQL row-level locking (`SELECT ... FOR UPDATE`)
- **State-based workflow & idempotency**: `Pending → Approved/Rejected`, `Approved → Paid`, server-derived `idempotency_key` (`req-<sha256>`) blocking duplicate `create_request` calls (`409 REQUEST_ALREADY_EXISTS`), and idempotent `approve_request` replay
- **Exact USD decimal arithmetic**: Stored and calculated in exact USD dollars (`NUMERIC(12, 2)` + Python `Decimal`, `CHECK > 0`, never floats, zero `*_cents` columns or outputs)
- **Clear validation errors**: Centralized error translator surfaces exact messages directly in `error.message` (e.g., `"Amount must be greater than zero."`)
- **Append-only audit trail**: Immutable `audit_events` written in the same transaction as every state change
- **MCP protocol compliance**: Third-party `fastmcp==4.2.12` over `stdio` (`show_banner=False`, logs routed strictly to `stderr`, role-based FastMCP `tags`)
- **Shared HTTP adapter**: FastAPI application with Swagger UI global auth (`StaffIdentityHeader`, `OAuthBearerToken`) and 8 role-based OpenAPI tag groups
- **Centralized env loading**: Single `load_dotenv(ENV_FILE, override=False)` in `app/config.py`; all modules read typed settings via `get_settings()`
- **Opt-in Bearer JWT auth**: `AUTH_MODE=jwt` verifies JWTs via `PyJWT` and maps `sub` to server-side `staff.staff_code` (ignoring forged token claims)
- **Persistent storage & GUI**: PostgreSQL 16 + pgAdmin 4 (`http://localhost:5050`) via `docker-compose.yml`
- **Comprehensive testing**: Service, FastAPI, JWT, live PostgreSQL concurrency, and real `stdio` FastMCP end-to-end tests

## Requirements

- Python `3.12` (managed in `.venv` via `uv`)
- `uv` (fast Python package manager - https://github.com/astral-sh/uv)
- Docker (for local PostgreSQL 16 and pgAdmin 4 via `docker-compose.yml`) or an existing PostgreSQL 16 instance

## Installation

1. **Install uv** (if not already installed):
   ```powershell
   # On Windows:
   powershell -c "irm https://astral.sh/uv/install.ps1 | iex"

   # On macOS/Linux:
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. **Open the repository**:
   ```powershell
   cd "d:\Community Funding Management"
   ```

3. **Create `.env` from template** (required by `docker-compose.yml` and `app/config.py` — no hardcoded passwords in code):
   ```powershell
   Copy-Item .env.example .env
   ```

4. **Start PostgreSQL 16 & pgAdmin 4**:
   ```powershell
   docker compose up -d --wait
   ```
   - **pgAdmin GUI**: http://localhost:5050 (server `Community Bridge (PostgreSQL)` is pre-registered from `docker/pgadmin-servers.json`; DB password is `POSTGRES_PASSWORD` from `.env`).

5. **Create the virtual environment and install pinned dependencies**:
   ```powershell
   uv venv --python 3.12 .venv
   uv pip install --python .venv\Scripts\python.exe -r requirements.txt
   ```

6. **Initialize the database with seed data**:
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.seed_reset
   ```

   This creates:
   - **2** nonprofit organizations (`1` Community Bridge, `2` Harborview Family Aid)
   - **6** staff members (IDs `1..6`, 3 per nonprofit — one per role)
   - **5** participants (`1, 2, 3` in nonprofit `1`; `4, 5` in nonprofit `2`)
   - **3** grant funds (`1` Housing Stability Grant `$10,000.00`, `2` Transit & Utilities Relief `$2,500.00`, `3` Family Emergency Fund `$5,000.00`)
   - **1** pre-approved seed request (`id = 1`, `$400.00`) in nonprofit `2` for cross-tenant isolation testing

Edit `.env` to override `DATABASE_URL`, `TEST_DATABASE_URL`, `POSTGRES_PASSWORD`, `PGADMIN_DEFAULT_EMAIL`, `PGADMIN_DEFAULT_PASSWORD`, `AUTH_MODE`, `STAFF_ID`, JWT settings, or `LOG_LEVEL`.

## Running the Server

The MCP server communicates over `stdio` using JSON-RPC. Set the `STAFF_ID` environment variable to a fixture `staff_code` (loaded automatically from `.env` if unset in the shell). All application logs go strictly to `stderr` and `show_banner=False` keeps `stdout` clean.

### Start the server as a case worker:
```powershell
# Windows PowerShell
$env:STAFF_ID="case_worker_1"
.\.venv\Scripts\python.exe -m app.mcp.server
```

```bash
# macOS/Linux
STAFF_ID=case_worker_1 .venv/bin/python -m app.mcp.server
```

### Start the optional FastAPI HTTP server:
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Open **Swagger UI** at http://127.0.0.1:8000/docs, click **Authorize**, and enter `X-Staff-Id` (e.g. `case_worker_1`) in `StaffIdentityHeader` (or `Authorization: Bearer <jwt>` in `OAuthBearerToken` when `AUTH_MODE=jwt`).

### Available fixture identities:
- `case_worker_1` (`staff.id = 1`) - Maya Patel (`case_worker`) at Community Bridge (nonprofit `1`)
- `program_manager_1` (`staff.id = 2`) - Jordan Lee (`program_manager`) at Community Bridge (nonprofit `1`)
- `finance_staff_1` (`staff.id = 3`) - Samira Chen (`finance_staff`) at Community Bridge (nonprofit `1`)
- `case_worker_2` (`staff.id = 4`) - Priya Nair (`case_worker`) at Harborview Family Aid (nonprofit `2`)
- `program_manager_2` (`staff.id = 5`) - Carlos Diaz (`program_manager`) at Harborview Family Aid (nonprofit `2`)
- `finance_staff_2` (`staff.id = 6`) - Hannah Kim (`finance_staff`) at Harborview Family Aid (nonprofit `2`)

*(Security: Role and nonprofit are read exclusively from the `staff` table by exact `staff_code` lookup — never parsed from the header string. Raw numbers like `"1"` or unknown codes return `401 IDENTITY_UNKNOWN`.)*

### Connecting with an MCP client:

The server is designed to work with MCP-compatible clients like Claude Desktop, Cursor, VS Code, or MCP Inspector. Configure your MCP client to connect via `stdio` and set the `STAFF_ID` environment variable.

Inspect interactively with MCP Inspector:
```powershell
npx @modelcontextprotocol/inspector -e STAFF_ID=case_worker_1 .\.venv\Scripts\python.exe -m app.mcp.server
```

Example MCP client configuration (e.g., for Claude Desktop / Cursor / VS Code):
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

## Running Tests

Ensure PostgreSQL 16 is running (`docker compose up -d --wait`). The test suite automatically creates and resets `community_bridge_test`.

### Run all tests:
```powershell
.\.venv\Scripts\pytest.exe
```

### Run specific test modules:
```powershell
.\.venv\Scripts\pytest.exe tests/test_service.py
.\.venv\Scripts\pytest.exe tests/test_api.py
.\.venv\Scripts\pytest.exe tests/test_jwt_auth.py
.\.venv\Scripts\pytest.exe tests/test_mcp_e2e.py
```

### Run with verbose output:
```powershell
.\.venv\Scripts\pytest.exe -v
```

Verified result: **45 passed, 0 failed** (`57.03s`, `fastmcp==4.2.12` + live PostgreSQL 16).

### Run with coverage report:
```powershell
.\.venv\Scripts\pytest.exe --cov=app --cov-report=html
```

## Running the Demo

An LLM-free demonstration script spawns the real `stdio` FastMCP server subprocess across fixture `staff_code` identities to showcase the complete workflow:

```powershell
.\.venv\Scripts\python.exe -m scripts.demo
```

This demo covers 11 case groups:
1. Seed reset (integer IDs `1..N`, exact USD balances) and tool discovery (all 12 tools as `case_worker_1`, no `whoami`)
2. Missing, unknown (`program_manager_999`), and raw-integer (`"1"`) identity rejection
3. Input validation (`"0.00"` → `"Amount must be greater than zero."`, `"12.345"`, injected `role`)
4. Request creation with automatic content-based idempotency (`req-<sha256>`), duplicate block (`REQUEST_ALREADY_EXISTS`), and client-supplied `idempotency_key` rejection (`VALIDATION_ERROR`)
5. RBAC enforcement across all 3 roles (`FORBIDDEN_ROLE`)
6. Cross-nonprofit isolation (`participant 4`, `fund 3`, seeded `request 1` → `NOT_FOUND`; same payload allowed in nonprofit `2`)
7. Approval (`Pending → Approved`, atomic reservation `$10,000.00 → $9,700.00`, idempotent re-approve, blocked reject after approve)
8. Payment (`committed → paid`, available stays `$9,700.00`, duplicate blocked, approve after paid blocked)
9. Rejection leaving Fund `2` unchanged (`$2,500.00`)
10. Insufficient funds (`$9,800.00` allowed as `Pending`, blocked on approve with `INSUFFICIENT_FUNDS` when only `$9,700.00` is available)
11. Final Fund `1` summary and append-only tenant-isolated audit trail (exactly 3 events for Request `2`; `[]` for `program_manager_2`)

Verified result: **`=== ALL DEMO CASES PASSED ===`** (`exit 0`, `32s`).

## Available MCP Tools

The server exposes **12** MCP tools. *(Note: `whoami` is intentionally exposed as HTTP `GET /whoami` only, not as an MCP tool.)*

### Request Management Tools

- **`create_request`** - Create a new `Pending` assistance request (Case Worker only; tags: `case_worker`, `requests`, `write`)
  - `participant_id`: Integer ID of an existing participant in the caller's nonprofit
  - `fund_id`: Integer ID of an existing grant fund in the caller's nonprofit
  - `category`: Enum (`rent`, `utilities`, `transportation`, `other`)
  - `purpose`: Description of assistance need (3–300 non-whitespace chars)
  - `amount_usd`: Positive USD decimal string (up to 2 decimal places, e.g., `"300.00"`; max `"$1,000,000.00"`)
  - *No `idempotency_key` input* — server automatically derives `req-<sha256>` from `nonprofit_id + participant_id + fund_id + category + normalized purpose + amount_usd`; resubmitting the exact same request returns `REQUEST_ALREADY_EXISTS`.

- **`approve_request`** - Atomically approve a `Pending` request and reserve funds (Program Manager only; tags: `program_manager`, `requests`, `write`). **Idempotent**: repeating on an already-`Approved` request returns the existing state and fund summary with zero duplicate reservation or audit row.
  - `request_id`: Integer ID of the request to approve

- **`reject_request`** - Reject a `Pending` request without affecting balances (Program Manager only; tags: `program_manager`, `requests`, `write`)
  - `request_id`: Integer ID of the request to reject
  - `reason` (optional): Rejection reason (max 300 chars)

- **`record_payment`** - Record a simulated full-amount payment once for an `Approved` request (Finance Staff only; tags: `finance_staff`, `payments`, `write`)
  - `request_id`: Integer ID of the approved request to pay
  - `reference_code` (optional): External/simulated reference code (max 64 chars)

### Query Tools

Accessible to all staff roles (tags: `all_staff`, `read`, plus domain tag):

- **`get_request`** - Get details for a specific request and its payment record if paid
  - `request_id`: Integer ID of the request

- **`list_requests`** - List requests with optional filters
  - `status` (optional): Filter by status (`pending`, `approved`, `rejected`, `paid`)
  - `fund_id` (optional): Filter by fund
  - `participant_id` (optional): Filter by participant

- **`get_participant`** - Get details for a specific participant in the caller's nonprofit
  - `participant_id`: Integer ID of the participant

- **`list_participants`** - List or search participants belonging to the caller's nonprofit
  - `query` (optional): Search query string

- **`get_fund`** - Get details and live USD balances for a specific fund
  - `fund_id`: Integer ID of the fund

- **`list_funds`** - List all grant funds and live USD balances for the caller's nonprofit

- **`get_fund_summary`** - Get aggregated fund statistics (`allocated_usd`, `committed_usd`, `paid_usd`, `available_usd`)
  - `fund_id` (optional): Integer ID of the fund (aggregates all funds in the caller's nonprofit when omitted)

- **`list_audit_events`** - List immutable append-only audit events in the caller's nonprofit
  - `request_id` (optional): Filter by request ID
  - `action` (optional): Filter by action name
  - `limit` (optional): Maximum number of events to return (default `50`)

## Architecture

### Components

```text
MCP Client (AI Assistant / demo.py)     HTTP Client (REST / Swagger / Pytest)
                ↓                                       ↓
   FastMCP Server (app/mcp/)                FastAPI App (app/main.py)
   - ToolGuardAndErrorMiddleware            - centralized_error_middleware
   - 12 @mcp_server.tool() funcs            - Global exception handlers
   - Zero DB / sqlalchemy imports           - 8 role-based OPENAPI_TAGS groups
                ↓                                       ↓
               Shared Error Translator (app/error_handler.py)
                                    ↓
                 Auth & RBAC Layer (app/auth/)
                                    ↓
   Focused Service Layer (app/services/) — Directory, Request, Payment, Audit
                                    ↓
   Tenant-Scoped Repositories (app/repositories/) — SELECT ... FOR UPDATE
                                    ↓
       SQLAlchemy ORM Models (app/models/, 1 entity per file)
                                    ↓
                   PostgreSQL 16 (docker-compose.yml)
```

### Key Design Decisions

- **FastMCP Framework**: Uses third-party `fastmcp==4.2.12` over `stdio` (`show_banner=False`, logs routed strictly to `stderr`) with zero direct database imports in `app/mcp/`
- **PostgreSQL 16 + SQLAlchemy**: ACID-compliant persistence with pooled engine, integer auto-increment PKs, and `docker-compose.yml` including pgAdmin 4
- **Exact USD Decimal Storage**: `NUMERIC(12, 2)` in PostgreSQL and Python `Decimal` throughout (`CHECK > 0`, never floats, zero `*_cents` columns or outputs)
- **Server-Side Identity Resolution**: Resolves role and nonprofit strictly from `staff.staff_code` (fixture mode via `STAFF_ID` / `X-Staff-Id`) or verified Bearer JWT (`AUTH_MODE=jwt`, ignoring forged claims)
- **Row-Level Locking**: `SELECT ... FOR UPDATE` prevents race conditions and overspending under concurrent approvals
- **Auto-Derived Idempotency**: `create_request` computes `req-<sha256>` server-side; `approve_request` supports idempotent replay without duplicate reservations or audit rows
- **Append-Only Audit Trail**: Immutable `audit_events` written in the same transaction as every state change
- **Shared Error Translation**: Both FastMCP and FastAPI route exceptions through `app/error_handler.py` for identical canonical JSON payloads

### Request State Machine

```text
Pending → Approved → Paid
   ↓         ↺ (idempotent replay)
Rejected (terminal)
```

**Allowed transitions:**
- `Pending → Approved` (requires `available_usd >= amount_usd`)
- `Approved → Approved` (idempotent replay — no duplicate reservation or audit row)
- `Pending → Rejected` (leaves funding unchanged)
- `Approved → Paid` (moves full amount from `committed` → `paid`; `available` unchanged)

**Forbidden transitions** (raise `INVALID_STATE_TRANSITION` or `PAYMENT_ALREADY_RECORDED`):
- Any transition from `Rejected` or `Paid`
- `Approved → Rejected`
- Direct `Pending → Paid`
- Repeated `record_payment`

### Fund Balance Calculations

Balances are derived dynamically from persisted rows using exact `Decimal` USD:
- **Allocated**: `funds.allocated_usd` (`NUMERIC(12, 2)`)
- **Committed**: `SUM(amount_usd)` of requests in `Approved` status
- **Paid**: `SUM(amount_usd)` of rows in `payments`
- **Available**: `Allocated - Committed - Paid`

**Invariant**: `committed_usd + paid_usd + available_usd == allocated_usd` and `available_usd >= Decimal("0.00")`.

## Role Permissions

| Operation | Case Worker (`case_worker_*`) | Program Manager (`program_manager_*`) | Finance Staff (`finance_staff_*`) |
| :--- | :---: | :---: | :---: |
| `create_request` | ✅ | ❌ | ❌ |
| `approve_request` | ❌ | ✅ | ❌ |
| `reject_request` | ❌ | ✅ | ❌ |
| `record_payment` | ❌ | ❌ | ✅ |
| Query tools (8) | ✅ | ✅ | ✅ |
| HTTP `GET /whoami` | ✅ | ✅ | ✅ |

## Database Reset

To reset the database and reload deterministic seed data:

```powershell
.\.venv\Scripts\python.exe -m scripts.seed_reset
```

This command:
- Drops all existing tables
- Recreates the schema (all 7 tables with sequential integer PKs)
- Loads fresh synthetic fixture data for both nonprofits

**Warning**: This deletes all existing data. Only use in development/testing.

## Error Handling

All FastMCP tool errors (`is_error: true`) and FastAPI errors share `app/error_handler.py` and return canonical JSON with stable error codes:

- **`IDENTITY_MISSING`** (`401`): Missing `STAFF_ID` / `X-Staff-Id`
- **`IDENTITY_UNKNOWN`** (`401`): Supplied `staff_code` does not exist
- **`INVALID_TOKEN`** (`401`): Missing, malformed, expired, or invalid Bearer JWT (`AUTH_MODE=jwt`)
- **`FORBIDDEN_ROLE`** (`403`): Caller role is not permitted for the action
- **`NOT_FOUND`** (`404`): Entity does not exist in the caller's nonprofit (prevents ID enumeration)
- **`METHOD_NOT_ALLOWED`** (`405`): Unsupported HTTP method
- **`INVALID_STATE_TRANSITION`** (`409`): Disallowed lifecycle transition
- **`INSUFFICIENT_FUNDS`** (`409`): Not enough available balance to approve
- **`PAYMENT_ALREADY_RECORDED`** (`409`): Duplicate payment attempt on an already-paid request
- **`REQUEST_ALREADY_EXISTS`** (`409`): Duplicate `create_request` matching an existing auto-derived `idempotency_key` in the nonprofit
- **`IDEMPOTENCY_KEY_CONFLICT`** (`409`): Defined in `app/auth/errors.py` (reserved; `create_request` derives keys server-side)
- **`VALIDATION_ERROR`** (`422`): Invalid input, non-positive/over-precision amount (specific message surfaced directly in `error.message`), or unexpected extra fields (e.g., `role`, `idempotency_key`)
- **`AUTH_CONFIG_ERROR`** (`500`): Missing JWT verification key/secret when `AUTH_MODE=jwt`
- **`INTERNAL_ERROR`** (`500`): Unexpected error (full traceback logged to `stderr` only)

Example error response:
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

## Development

### Project Structure

```text
app/
├── __init__.py
├── main.py                   # FastAPI HTTP adapter, Swagger auth & 8 role-based tags
├── config.py                 # Single load_dotenv() loader, Settings & stderr-only logging
├── error_handler.py          # Shared canonical error translator (HTTP + FastMCP)
├── database/
│   ├── __init__.py
│   ├── session.py            # Pooled PostgreSQL engine & begin_transaction()
│   └── seed.py               # Deterministic seed data (IDs 1..N, staff_code, USD Decimal)
├── models/                   # One ORM entity per module (Integer auto-increment PKs)
│   ├── __init__.py
│   ├── enums.py
│   ├── nonprofit.py
│   ├── staff.py              # id PK + unique staff_code (<role>_<nonprofit_id>)
│   ├── participant.py
│   ├── fund.py               # allocated_usd NUMERIC(12, 2) CHECK > 0
│   ├── assistance_request.py # amount_usd NUMERIC(12, 2), NOT NULL idempotency_key
│   ├── payment.py            # amount_usd NUMERIC(12, 2), UNIQUE(request_id)
│   └── audit_event.py        # append-only audit trail
├── schemas/                  # Pydantic v2 schemas split by business domain
│   ├── __init__.py
│   ├── common.py             # StrictInput, EntityId, parse_usd_amount, format_usd
│   ├── identity.py           # StaffIdentityOut
│   ├── participant.py        # Participant lookup schemas
│   ├── fund.py               # Fund & summary schemas (USD strings only)
│   ├── request.py            # CreateRequestExternalInput (5 fields), RequestOut
│   ├── payment.py            # Simulated payment schemas
│   └── audit.py              # Append-only audit event schemas
├── repositories/
│   ├── __init__.py
│   ├── funding.py            # Tenant-scoped queries + SELECT ... FOR UPDATE (Decimal USD)
│   └── staff.py              # Staff lookup by unique staff_code
├── services/
│   ├── __init__.py
│   ├── mappers.py            # Pure ORM-to-Pydantic mappers & UTC helper
│   ├── audit_service.py      # Append-only audit trail service
│   ├── directory_service.py  # Identity, participant, fund & summary queries
│   ├── request_service.py    # Auto-derived idempotency_key, create, approve, reject
│   ├── payment_service.py    # Single-execution simulated payments
│   ├── funding_service.py    # Thin facade composing focused services
│   └── runner.py             # Session/identity runner keeping MCP tools DB-free
├── auth/
│   ├── __init__.py
│   ├── errors.py             # Typed AppError hierarchy
│   ├── jwt_auth.py           # Opt-in Bearer JWT verification (AUTH_MODE=jwt)
│   └── identity.py           # Server-side staff_code resolution & role guards
└── mcp/
    ├── __init__.py
    ├── tools.py              # 12 @mcp_server.tool() FastMCP definitions with role tags
    └── server.py             # FastMCP server + ToolGuardAndErrorMiddleware

docker/
└── pgadmin-servers.json      # Pre-registered pgAdmin server config

scripts/
├── seed_reset.py             # Standalone repeatable DB reset CLI
└── demo.py                   # Full 11-group LLM-free FastMCP client demo

tests/
├── conftest.py               # PostgreSQL test DB fixture (community_bridge_test)
├── test_service.py           # Lifecycle, USD math, auto idempotency, $9,800 case, audit, concurrency
├── test_api.py               # FastAPI integration, OpenAPI tags/schemas & centralized errors
├── test_jwt_auth.py          # Opt-in Bearer JWT verification tests
└── test_mcp_e2e.py           # Real stdio FastMCP client/server E2E test

.hash/specs/community-bridge-funding/
├── .config.hash              # Spec metadata (cb-mcp-001)
├── requirements.md           # EARS requirements & acceptance criteria
├── design.md                 # Architecture, ERD, tools & security design
├── tasks.md                  # Completed 9-wave implementation plan
└── tasks.meta.json           # Verified PostgreSQL + FastMCP test summary

docs/
└── TRACEABILITY.md           # REQ-xx / EXT-xx → code → test mapping

docker-compose.yml            # PostgreSQL 16 + pgAdmin 4 (localhost:5050)
pyproject.toml                # Ruff & Mypy configuration
pytest.ini                    # Pytest configuration
requirements.txt              # Pinned dependencies
.env.example                  # Environment variable template
```

### Adding New Tools

1. Add input/output Pydantic v2 schemas in `app/schemas/` (inheriting from `StrictInput` where applicable)
2. Implement business logic and role guards (`app/auth/identity.py`) in the appropriate service under `app/services/`, writing an audit event if state changes
3. Register the tool in `app/mcp/tools.py` using `@mcp_server.tool()` with role tags and register its allowed parameter names with `_track(...)`
4. Keep `app/mcp/` free of direct database or SQLAlchemy imports; errors are translated automatically by `app/error_handler.py`
5. Add unit, API, and MCP E2E tests covering success and error cases

### Running Linting

```powershell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

Verified results:
- `ruff check .` → `All checks passed!`
- `ruff format --check .` → `54 files already formatted`

### Running Type Checking

```powershell
.\.venv\Scripts\mypy.exe app
```

Verified result: `Success: no issues found in 42 source files`

## Testing Strategy

### Service Layer Tests (`test_service.py`)
- Request state machine transitions, invalid transitions, and retry protection
- Exact `Decimal` USD parsing, formatting, and balance calculations (including the `$9,800` request after `$300` reserved case)
- Automatic content-based `idempotency_key` deduplication and rejection of client-supplied `idempotency_key` and extra permission fields
- Role-based access control, cross-nonprofit isolation, and missing/unknown identity handling
- Append-only audit events and tenant isolation
- Concurrent duplicate `create_request` and competing approval tests

### FastAPI Integration Tests (`test_api.py`)
- Health endpoint and authentication failures
- Full HTTP lifecycle and cross-tenant protection
- Auto `idempotency_key` duplicate blocking and input validation
- Centralized error payloads for HTTP and unexpected errors (including unknown MCP tools)

### JWT Auth Tests (`test_jwt_auth.py`)
- Valid Bearer JWT maps `sub` to server-side `staff.staff_code` and ignores forged token claims
- Missing, malformed, expired, and invalid tokens rejected with `INVALID_TOKEN`

### MCP End-to-End Tests (`test_mcp_e2e.py`)
- Real `stdio` FastMCP client/server end-to-end lifecycle test

### Concurrent Approval Test

The system includes a live PostgreSQL concurrency test verifying atomic budget reservation under race conditions (`test_competing_concurrent_approvals_cannot_overspend` in `tests/test_service.py`):

```python
def test_competing_concurrent_approvals_cannot_overspend(session_factory):
    # Setup: Fund 2 ($2,500.00), two pending requests for $2,000.00 each
    # Execute: Approve both requests concurrently with threading.Barrier(2)
    # Verify: outcomes == ["approved", "insufficient_funds"]
    # Verify: committed_usd == "$2,000.00" and available_usd == "$500.00"
```

This test ensures PostgreSQL `SELECT ... FOR UPDATE` row-level locking prevents overspending when multiple approvals compete for the same fund.

## Production Considerations

**Note**: This implementation already includes PostgreSQL 16 with connection pooling, opt-in Bearer JWT auth (`AUTH_MODE=jwt`), and append-only audit events. For full production deployment, consider:

### Security
- Enforce `AUTH_MODE=jwt` with asymmetric signing keys (`JWT_PUBLIC_KEY`), strict `JWT_ISSUER`, and `JWT_AUDIENCE` validation
- Terminate HTTPS/TLS in front of the FastAPI HTTP adapter
- Add rate limiting on request creation, approval, and payment operations
- Store database credentials and JWT secrets in a secrets manager

### Scalability
- Tune SQLAlchemy connection pool sizing for expected concurrency
- Consider read replicas for heavy query workloads (`list_requests`, `list_funds`, `list_audit_events`)
- Add caching for read-heavy directory lookups if needed

### Monitoring
- Ship structured `stderr` logs to a centralized log aggregator
- Add metrics collection (request counts, error rates, lock wait latency)
- Set up alerting for `INTERNAL_ERROR`, auth failures, and database connection issues

### Data Management
- Add versioned database migrations with Alembic instead of `seed_reset`
- Configure automated PostgreSQL backups and point-in-time recovery
- Define retention and archival policies for `audit_events` and assistance records

## Troubleshooting

### Server won't start
- Verify Python `3.12` virtual environment exists (`.venv\Scripts\python.exe`) and dependencies are installed from `requirements.txt`
- Verify Docker Desktop and PostgreSQL 16 are running: `docker compose up -d --wait`
- Confirm container health: `docker compose ps`
- Confirm `DATABASE_URL` in `.env` matches `docker-compose.yml` (`127.0.0.1:5432`)

### Authentication errors
- In `AUTH_MODE=fixture`, confirm `STAFF_ID` (MCP) or `X-Staff-Id` (HTTP) is one of the 6 seeded `staff_code` values (`case_worker_1`, `program_manager_1`, `finance_staff_1`, `case_worker_2`, `program_manager_2`, `finance_staff_2`) — raw numbers like `"1"` return `IDENTITY_UNKNOWN`
- In `AUTH_MODE=jwt`, confirm `Authorization: Bearer <jwt>` is valid, unexpired, and matches `JWT_SECRET`/`JWT_PUBLIC_KEY`, `JWT_ISSUER`, and `JWT_AUDIENCE`
- Run `.\.venv\Scripts\python.exe -m scripts.seed_reset` if seed data is missing or corrupted

### Tests failing
- Ensure PostgreSQL 16 is running: `docker compose up -d --wait`
- Reset database: `.\.venv\Scripts\python.exe -m scripts.seed_reset`
- Clear pytest cache: `.\.venv\Scripts\pytest.exe --cache-clear`

### JSON decode error with `curl.exe` on Windows PowerShell 5.1
- PowerShell 5.1 strips inner double quotes when passing `'{"a":"b"}'` to `curl.exe`. Pipe JSON via `-d "@-"`:
  ```powershell
  '{"participant_id":1,"fund_id":1,"category":"rent","purpose":"Rent help","amount_usd":"300.00"}' | curl.exe -X POST -H "X-Staff-Id: case_worker_1" -H "Content-Type: application/json" -d "@-" http://127.0.0.1:8000/requests
  ```
- Or use Swagger UI at http://127.0.0.1:8000/docs.

## License

This project is provided as-is for evaluation purposes.

## Support

For questions or issues with this implementation, please refer to the project documentation:
- [.hash/specs/community-bridge-funding/requirements.md](.hash/specs/community-bridge-funding/requirements.md)
- [.hash/specs/community-bridge-funding/design.md](.hash/specs/community-bridge-funding/design.md)
- [.hash/specs/community-bridge-funding/tasks.md](.hash/specs/community-bridge-funding/tasks.md)
- [SPECIFICATION.md](SPECIFICATION.md)
- [docs/TRACEABILITY.md](docs/TRACEABILITY.md)
- [docs/AI_WORKFLOW.md](docs/AI_WORKFLOW.md) (AI workflow examples, actual time log, known limitations & deferred work)
