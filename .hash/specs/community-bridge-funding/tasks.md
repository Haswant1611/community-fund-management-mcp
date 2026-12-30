# Implementation Plan

## Overview

Completed 9-wave implementation plan for the **Community Bridge Emergency Assistance Funding MCP Server**, aligned with the current codebase.

**Final Verified Status:**
- `.\.venv\Scripts\ruff.exe check .` → `All checks passed!`
- `.\.venv\Scripts\ruff.exe format --check .` → `54 files already formatted`
- `.\.venv\Scripts\mypy.exe app` → `Success: no issues found in 42 source files`
- `.\.venv\Scripts\pytest.exe -v` → **`45 passed in 57.03s`** (PostgreSQL 16 + `fastmcp==4.2.12`)
- `.\.venv\Scripts\python.exe -m scripts.demo` → **`=== ALL DEMO CASES PASSED ===`** (`32s`)

## Tasks

### 1. Project Setup, Infrastructure & Centralized Env

_Requirements: 12.1-12.3, 14.2, 2.5_

- [x] 1.1 Python 3.12 `.venv` (`uv`), pinned `requirements.txt` (`fastmcp==4.2.12`, `fastapi`, `sqlalchemy`, `psycopg[binary]`, `pydantic`, `PyJWT`, `pytest`)
- [x] 1.2 `docker-compose.yml` running **PostgreSQL 16** + **pgAdmin 4** (`http://localhost:5050`, `docker/pgadmin-servers.json`)
- [x] 1.3 Single startup `load_dotenv(ENV_FILE, override=False)` in `app/config.py`, typed `Settings`, and `stderr`-only logging

### 2. ORM Models (Auto-Increment Integer IDs & Exact USD `NUMERIC(12, 2)`)

_Requirements: 1.1, 1.2, 4.5, 9.1, 12.2, 12.4, 17.4_

- [x] 2.1 Pooled PostgreSQL engine & `begin_transaction()` in `app/database/session.py`
- [x] 2.2 Split entity modules (`app/models/`): `enums`, `nonprofit`, `staff` (incl. unique `staff_code`), `participant`, `fund` (`allocated_usd`), `assistance_request` (`amount_usd`, `NOT NULL idempotency_key`), `payment` (`amount_usd`, `UNIQUE(request_id)`), `audit_event`

### 3. Domain-Split Pydantic Schemas (USD-Only, No Input `idempotency_key`)

_Requirements: 4.1, 4.3, 9.2-9.4, 10.7, 17.4_

- [x] 3.1 `app/schemas/common.py` (`EntityId`, `USD_QUANTUM`, `ZERO_USD`, `MAX_REQUEST_AMOUNT_USD`, `parse_usd_amount`, `format_usd`, `StrictInput`)
- [x] 3.2 Domain modules (`identity`, `participant`, `fund`, `request`, `payment`, `audit`) with `CreateRequestExternalInput` accepting only 5 fields (`participant_id`, `fund_id`, `category`, `purpose`, `amount_usd`) and zero `*_cents` outputs

### 4. Repositories, Auth & Centralized Error Handling

_Requirements: 1.3-1.5, 2.1-2.4, 3.1-3.6, 6.4, 15.1-15.4, 17.2-17.3_

- [x] 4.1 `StaffRepository.get_staff_with_nonprofit(staff_code)` + tenant-scoped `FundingRepository` (`SELECT ... FOR UPDATE`, batched `get_all_fund_balances`, append-only `audit_events`)
- [x] 4.2 `app/auth/errors.py` (incl. `RequestAlreadyExistsError`), `identity.py` (strict `staff_code` DB lookup), `jwt_auth.py` (opt-in `AUTH_MODE=jwt`)
- [x] 4.3 `app/error_handler.py` (`translate_exception` stripping `"Value error, "` and surfacing specific validation messages directly in `error.message`)

### 5. Focused Services & Auto-Derived Idempotency

_Requirements: 4.2-4.4, 5.1-5.5, 6.1-6.5, 7.1-7.6, 8.1-8.5, 17.1, 17.4_

- [x] 5.1 `mappers.py`, `audit_service.py`, `directory_service.py`, `payment_service.py`, `funding_service.py`, `runner.py`
- [x] 5.2 `request_service.py`: deterministic `build_request_idempotency_key()` (`req-<sha256>`) blocking duplicate requests (`409 REQUEST_ALREADY_EXISTS`), atomic idempotent `approve_request`, and `reject_request`

### 6. FastMCP Server & FastAPI HTTP Adapter

_Requirements: 10.1-10.8, 11.1-11.5, 14.1-14.5, 17.3_

- [x] 6.1 `app/mcp/server.py` (`FastMCP`, `ToolGuardAndErrorMiddleware`, `show_banner=False`) + `app/mcp/tools.py` (**12 tools** with role tags; no `whoami` MCP tool; no `idempotency_key` input)
- [x] 6.2 `app/main.py` sharing `FundingService`, global Swagger auth (`StaffIdentityHeader`, `OAuthBearerToken`), and **8 role-based `OPENAPI_TAGS`**

### 7. Seed Reset, Full Test Suite & 11-Group Demo

_Requirements: 13.1-13.5, 16.1-16.5_

- [x] 7.1 `app/database/seed.py` & `scripts/seed_reset.py` (IDs `1..N`, `staff_code` values `case_worker_1..finance_staff_2`, `Decimal` USD amounts)
- [x] 7.2 `tests/test_service.py` (incl. `$9,800.00` vs `$9,700.00` `INSUFFICIENT_FUNDS`, auto `idempotency_key`, rejected client key, concurrent approval & duplicate create)
- [x] 7.3 `tests/test_api.py` (OpenAPI tags, absence of `idempotency_key` in input schema, `"Amount must be greater than zero."`, `staff_code` auth, centralized errors)
- [x] 7.4 `tests/test_jwt_auth.py` (valid token using `staff_code`, forged claims ignored, invalid tokens `401`)
- [x] 7.5 `tests/test_mcp_e2e.py` (real `stdio` FastMCP E2E covering 12 tools, duplicate block, rejected extra key, zero-amount message, idempotent approve, payment, audit trail)
- [x] 7.6 `scripts/demo.py` (11 case groups `0`–`11c`, verified `=== ALL DEMO CASES PASSED ===` in `32s`)

### 8. Documentation Alignment

_Requirements: Assessment deliverables_

- [x] 8.1 Sync `README.md` and `.hash/specs/community-bridge-funding/` (`requirements.md`, `design.md`, `tasks.md`, `tasks.meta.json`) with current code

## Task Dependency Graph

```json
{
  "waves": [
    {
      "id": 0,
      "tasks": ["1.1", "1.2", "1.3"]
    },
    {
      "id": 1,
      "tasks": ["2.1", "2.2"]
    },
    {
      "id": 2,
      "tasks": ["3.1", "3.2"]
    },
    {
      "id": 3,
      "tasks": ["4.1", "4.2", "4.3"]
    },
    {
      "id": 4,
      "tasks": ["5.1", "5.2"]
    },
    {
      "id": 5,
      "tasks": ["6.1", "6.2"]
    },
    {
      "id": 6,
      "tasks": ["7.1"]
    },
    {
      "id": 7,
      "tasks": ["7.2", "7.3", "7.4", "7.5", "7.6"]
    },
    {
      "id": 8,
      "tasks": ["8.1"]
    }
  ]
}
```

## Notes

### Checkpoint 1: Foundation Complete
- Python `3.12` environment, `docker-compose.yml` (PostgreSQL 16 + pgAdmin 4), and centralized `.env` config ready
- **Verification**: Containers healthy, settings loaded from `.env` with `stderr`-only logging

### Checkpoint 2: Data & Schema Layers Complete
- All 7 ORM tables use integer auto-increment PKs and `NUMERIC(12, 2)` USD columns
- Domain-split Pydantic v2 schemas enforce `extra="forbid"` and exclude `idempotency_key` from external inputs
- **Verification**: Clean metadata creation and strict USD validation

### Checkpoint 3: Core Services, Auth & Adapters Complete
- `StaffRepository`, tenant-scoped `FundingRepository`, `app/auth/`, `app/error_handler.py`, and focused services wired up
- 12 FastMCP tools (`stdio`) and FastAPI HTTP adapter sharing `FundingService`
- **Verification**: Zero DB imports in `app/mcp/` and `app/main.py`; 8 role-based Swagger tag groups

### Checkpoint 4: Testing Complete
- `test_service.py`, `test_api.py`, `test_jwt_auth.py`, and `test_mcp_e2e.py` passing live against PostgreSQL 16
- **Verification**: `pytest -v` reports **45 passed in 57.03s**

### Checkpoint 5: Deliverables Ready
- `scripts/demo.py` completes all 11 case groups end-to-end over `stdio`
- `README.md` and `.hash/specs/community-bridge-funding/` aligned with current code
- **Verification**: `=== ALL DEMO CASES PASSED ===` (`32s`), `ruff` and `mypy` clean

## Verification Criteria

### Functional Verification
- ✅ All 12 MCP tools discoverable and callable (no `whoami` MCP tool)
- ✅ Request state machine enforces allowed transitions and idempotent `approve_request`
- ✅ Auto-derived `idempotency_key` blocks duplicate `create_request` calls (`409 REQUEST_ALREADY_EXISTS`)
- ✅ Fund balance invariant holds after all operations
- ✅ Cross-nonprofit access consistently blocked (`404 NOT_FOUND`)
- ✅ Role-based permissions enforced for all tools and HTTP endpoints
- ✅ Concurrent approvals prevent overspending via `SELECT ... FOR UPDATE`

### Technical Verification
- ✅ Database transactions roll back atomically on errors
- ✅ Monetary amounts stored and calculated in exact USD (`NUMERIC(12, 2)` + `Decimal`)
- ✅ MCP protocol compliance (`fastmcp==4.2.12`, `stdio`, `show_banner=False`, `stderr` logs)
- ✅ No internal errors or tracebacks leak to responses
- ✅ Append-only `audit_events` written in the same transaction as every state change

### Testing Verification
- ✅ Requirement traceability mapped in `docs/TRACEABILITY.md`
- ✅ Concurrent approval and concurrent duplicate create tests pass live on PostgreSQL 16
- ✅ End-to-end `stdio` MCP test completes full workflow
- ✅ JWT auth tests confirm forged claims are ignored
- ✅ Validation errors surface clean messages directly in `error.message`

## Notes for Implementation

### Critical Implementation Details

1. **Database Transactions**: Wrap every state-changing operation in `with begin_transaction(self.db_session):`
2. **Row Locking**: Use `SELECT ... FOR UPDATE` on `assistance_requests` and `funds` during approval, rejection, and payment recording
3. **Exact USD**: Always use `NUMERIC(12, 2)` and Python `Decimal` — never floats or `*_cents` columns/outputs
4. **Server-Side Identity**: Resolve `staff.staff_code` strictly from PostgreSQL; call `require_roles()` before every mutation
5. **Centralized Errors**: Route all exceptions through `app/error_handler.py:translate_exception(...)`

### Time Allocation & Workflow Notes

- Organized across 9 dependency waves (Waves 0–8), from project infrastructure and ORM models through services, adapters, live PostgreSQL verification, and documentation alignment.

### AI Agent Delegation Strategy

- Share `requirements.md`, `design.md`, and the target wave/task list for scoped changes
- Verify each wave with `ruff check .`, `ruff format --check .`, `mypy app`, and targeted `pytest` runs

### Known Risks

- **Docker Dependency**: Live tests and demo require PostgreSQL 16 running via `docker compose up -d --wait`
- **PowerShell 5.1 Quoting**: Passing raw JSON strings to `curl.exe` requires piping via `-d "@-"`

## Success Criteria

The implementation is complete when:

1. All checkpoints (1–5) are verified
2. `ruff check .`, `ruff format --check .`, and `mypy app` pass with zero errors
3. `pytest -v` passes (**45/45**) including live PostgreSQL concurrency and `stdio` FastMCP E2E tests
4. `python -m scripts.demo` prints `=== ALL DEMO CASES PASSED ===`
5. `README.md`, `docs/TRACEABILITY.md`, and `.hash/specs/community-bridge-funding/` match the codebase
