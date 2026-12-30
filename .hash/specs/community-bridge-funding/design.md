# Design Document

## Overview

The **Community Bridge Emergency Assistance Funding MCP Server** is a headless application that exposes emergency assistance request management, atomic grant fund reservations, simulated payments, and append-only audit trails through the Model Context Protocol (MCP) using third-party **`fastmcp==4.2.12`**, alongside an optional **FastAPI** HTTP adapter sharing the exact same service layer.

### Key Design Decisions

1. **Third-Party `fastmcp==4.2.12`**: 12 `@mcp_server.tool()` handlers tagged by role/domain/access, `strict_input_validation=True`, `mask_error_details=True`, `show_banner=False`, and `ToolGuardAndErrorMiddleware` (`Middleware.on_call_tool`) rejecting unknown tools and extra/injected arguments.
2. **PostgreSQL 16 Only + pgAdmin 4 GUI**: Pooled PostgreSQL engine (`psycopg` v3, `pool_pre_ping=True`) plus pre-registered pgAdmin 4 (`http://localhost:5050`, `docker/pgadmin-servers.json`) in `docker-compose.yml`. No SQLite fallback.
3. **Auto-Increment Integer IDs & Unique `staff_code`**: All 7 tables use `INTEGER` auto-increment primary and foreign keys (`1, 2, 3...`). `staff` adds unique `staff_code` (`<role>_<nonprofit_id>`, e.g., `case_worker_1`) strictly for header/env/JWT `sub` DB lookup — role and nonprofit are never parsed from the string.
4. **Exact USD (`NUMERIC(12, 2)` + `Decimal`)**: All currency columns, validation, calculations, and outputs use exact USD dollars (zero floating-point arithmetic, zero `*_cents` fields anywhere in `app/` or `scripts/`).
5. **Server-Derived Content-Based `idempotency_key`**: Removed from all API/Swagger/MCP inputs (`422` if sent). Derived deterministically in `RequestService` as `req-<sha256[:32]>` from `nonprofit_id + participant_id + fund_id + category + normalized purpose + amount_usd` (`NOT NULL`, `UNIQUE(nonprofit_id, idempotency_key)`). Duplicate submissions return `409 REQUEST_ALREADY_EXISTS` (`"Request already exists."` with `existing_request_id`).
6. **Centralized Env & Error Handling**: `app/config.py` calls `load_dotenv(ENV_FILE, override=False)` once. `app/error_handler.py:translate_exception(...)` formats all HTTP and MCP errors canonically (`{"success": false, "error": {"code", "message", "details"}}`) and surfaces clean validation messages directly in `error.message` (e.g., `"Amount must be greater than zero."`).
7. **Swagger UI Role Grouping**: Global auth schemes `StaffIdentityHeader` (`X-Staff-Id`) and `OAuthBearerToken` (`Authorization: Bearer <jwt>`) plus 8 role-based `OPENAPI_TAGS` groups.
8. **Row-Level Locking (`SELECT ... FOR UPDATE`)**: Locks `assistance_requests` and `funds` inside `begin_transaction()` during `approve_request`, `reject_request`, and `record_payment`.

## Architecture

## Components and Interfaces

### Component Diagram

```text
MCP Client (AI / scripts/demo.py)       HTTP Client (REST / Swagger / Pytest)
                │                                        │
                ▼                                        ▼
┌────────────────────────────────────┐ ┌──────────────────────────────────┐
│  FastMCP Server (app/mcp/)         │ │  FastAPI App (app/main.py)       │
│  - ToolGuardAndErrorMiddleware     │ │  - centralized_error_middleware  │
│  - 12 @mcp_server.tool() handlers  │ │  - Global exception handlers     │
│  - Zero DB / sqlalchemy imports    │ │  - 8 role-based OPENAPI_TAGS     │
└───────────────────┬────────────────┘ └────────────────┬─────────────────┘
                    │                                   │
                    └──────────────────┬────────────────┘
                                       ▼
                    ┌───────────────────────────────────┐
                    │  Centralized Error Translator     │
                    │  app/error_handler.py             │
                    └──────────────────┬────────────────┘
                                       ▼
                    ┌───────────────────────────────────┐
                    │  Auth & RBAC Layer (app/auth/)    │
                    │  - identity.py / jwt_auth.py      │
                    │  - require_roles() / errors.py    │
                    └──────────────────┬────────────────┘
                                       ▼
                    ┌───────────────────────────────────┐
                    │  Service Layer (app/services/)    │
                    │  - runner.py (execute_as_staff)   │
                    │  - funding_service.py (facade)    │
                    │  - directory_service.py           │
                    │  - request_service.py             │
                    │  - payment_service.py             │
                    │  - audit_service.py               │
                    │  - mappers.py (UTC + USD helpers) │
                    └──────────────────┬────────────────┘
                                       ▼
                    ┌───────────────────────────────────┐
                    │  Repositories (app/repositories/) │
                    │  - funding.py (tenant-scoped +    │
                    │    SELECT ... FOR UPDATE locks)   │
                    │  - staff.py (lookup by staff_code)│
                    └──────────────────┬────────────────┘
                                       ▼
                    ┌───────────────────────────────────┐
                    │  ORM Models (app/models/, 1/file) │
                    │  - Integer auto-increment PKs     │
                    │  - NUMERIC(12, 2) USD columns     │
                    └──────────────────┬────────────────┘
                                       ▼
                    ┌───────────────────────────────────┐
                    │  PostgreSQL 16 + pgAdmin 4 GUI    │
                    │  docker-compose.yml               │
                    └───────────────────────────────────┘
```

### Request Flow Example

1. MCP Client sends `approve_request` tool call via `stdio` (or HTTP client calls `POST /requests/{id}/approve`)
2. `ToolGuardAndErrorMiddleware` validates the tool name and argument keys and delegates to `execute_as_staff(...)`
3. `resolve_staff_identity()` looks up `staff.staff_code` in PostgreSQL via `StaffRepository`, and `require_roles()` verifies `program_manager`
4. `RequestService.approve_request()` executes inside `begin_transaction(self.db_session)`:
   - Lock `assistance_requests` row (`SELECT ... FOR UPDATE`)
   - If already `Approved`, return idempotently with current fund summary (no second reservation or audit row)
   - Verify status is `Pending` (else raise `InvalidStateTransitionError`)
   - Lock `funds` row (`SELECT ... FOR UPDATE`) and compute live `available_usd`
   - Reject with `InsufficientFundsError` if `available_usd < request.amount_usd`
   - Update request status to `Approved`, `decided_by_staff_id`, and UTC `decided_at`
   - Append `request_approved` event to `audit_events`
   - Commit transaction (releasing row locks)
5. Return canonical JSON success payload (or translated error payload via `app/error_handler.py`)

## Data Models

All primary and foreign keys are **`INTEGER` auto-increment** (`1, 2, 3...`). All currency columns are **`NUMERIC(12, 2)`** (`CHECK > 0`).

### Entity Relationship Diagram

```text
┌───────────────────┐
│    nonprofits     │
│───────────────────│
│ id (PK int)       │
│ name              │
│ created_at        │
└─────────┬─────────┘
          │ 1:N
          ├──────────────────┬──────────────────┬──────────────────┐
          ▼                  ▼                  ▼                  ▼
┌──────────────────┐ ┌────────────────┐ ┌─────────────────┐ ┌──────────────────┐
│      staff       │ │  participants  │ │      funds      │ │   audit_events   │
│──────────────────│ │────────────────│ │─────────────────│ │──────────────────│
│ id (PK int)      │ │ id (PK int)    │ │ id (PK int)     │ │ id (PK int)      │
│ staff_code (UQ)  │ │ nonprofit_id   │ │ nonprofit_id    │ │ nonprofit_id     │
│ nonprofit_id     │ │ full_name      │ │ name            │ │ actor_staff_id   │
│ name             │ │ external_ref   │ │ allocated_usd   │ │ actor_role       │
│ email (UQ)       │ │ created_at     │ │   NUMERIC(12,2) │ │ action (CHECK)   │
│ role (CHECK)     │ └───────┬────────┘ │ created_at      │ │ entity_type      │
│ created_at       │         │          └────────┬────────┘ │ entity_id (idx)  │
└──────────────────┘         │ N:1          N:1  │          │ request_id (idx) │
                             └─────────┬─────────┘          │ details_json     │
                                       ▼                    │ created_at (idx) │
                          ┌────────────────────────┐        └──────────────────┘
                          │  assistance_requests   │
                          │────────────────────────│
                          │ id (PK int)            │
                          │ nonprofit_id (FK)      │
                          │ participant_id (FK)    │
                          │ fund_id (FK)           │
                          │ idempotency_key (UQ*)  │
                          │ category (CHECK)       │
                          │ purpose                │
                          │ amount_usd NUMERIC     │
                          │ status (CHECK)         │
                          │ created_by_staff_id    │
                          │ created_at             │
                          │ decided_by_staff_id    │
                          │ decided_at             │
                          │ rejection_reason       │
                          └───────────┬────────────┘
                                      │ 1:0..1 (UNIQUE request_id)
                                      ▼
                          ┌────────────────────────┐
                          │        payments        │
                          │────────────────────────│
                          │ id (PK int)            │
                          │ nonprofit_id (FK)      │
                          │ request_id (FK, UQ)    │
                          │ fund_id (FK)           │
                          │ amount_usd NUMERIC     │
                          │ recorded_by_staff_id   │
                          │ reference_code         │
                          │ paid_at                │
                          └────────────────────────┘
  * UQ(nonprofit_id, idempotency_key)
```

### Entity Descriptions

#### `nonprofits`
- Root entity for multi-tenant data isolation (`1` Community Bridge, `2` Harborview Family Aid)
- All other entities belong to exactly one nonprofit via `nonprofit_id`

#### `staff`
- System users with server-side RBAC permissions
- `staff_code`: Unique human-readable identifier (`<role>_<nonprofit_id>`, e.g., `case_worker_1`) used strictly for DB lookup
- `role`: `case_worker`, `program_manager`, or `finance_staff` (`CHECK` constraint)
- `email`: Unique email address

#### `participants`
- Existing individuals eligible for emergency assistance within a nonprofit
- `external_ref`: Unique within the nonprofit (`UNIQUE(nonprofit_id, external_ref)`)

#### `funds`
- Grant-funded allocation owned by one nonprofit
- `allocated_usd`: Total fixed allocation as positive `NUMERIC(12, 2)` (`CHECK > 0`)
- `committed_usd`, `paid_usd`, and `available_usd` are derived dynamically from `assistance_requests` and `payments`

#### `assistance_requests`
- Immutable request for a participant funded by one fund
- `idempotency_key`: `NOT NULL`, `UNIQUE(nonprofit_id, idempotency_key)`, derived server-side (`req-<sha256[:32]>`)
- `category`: `rent`, `utilities`, `transportation`, or `other` (`CHECK` constraint)
- `amount_usd`: Positive `NUMERIC(12, 2)` (`CHECK > 0`)
- `status`: `Pending`, `Approved`, `Rejected`, or `Paid` (`CHECK` constraint)
- Tracks `created_by_staff_id`/`created_at`, `decided_by_staff_id`/`decided_at`, and `rejection_reason`

#### `payments`
- Simulated full-amount payment record linked to an `Approved` request
- `request_id`: `UNIQUE` constraint guaranteeing payment succeeds at most once per request
- `amount_usd`: Positive `NUMERIC(12, 2)` (`CHECK > 0`)
- Tracks `recorded_by_staff_id`, optional `reference_code`, and UTC `paid_at`

#### `audit_events`
- Immutable append-only compliance record written in the same transaction as each state change
- `action`: `CHECK` constraint (`request_created`, `request_approved`, `request_rejected`, `payment_recorded`)
- Indexed on `entity_id`, `request_id`, and `created_at`

### Database Constraints

- Foreign keys enforce referential integrity across all 7 tables
- Explicit `nonprofit_id` ownership columns on every domain table
- `UNIQUE` constraints on `staff.staff_code`, `staff.email`, `(participants.nonprofit_id, participants.external_ref)`, `(assistance_requests.nonprofit_id, assistance_requests.idempotency_key)`, and `payments.request_id`
- `CHECK` constraints enforce positive `NUMERIC(12, 2)` amounts and valid enum values

## MCP Tool Interface

### Tool Catalog

The server exposes **12** MCP tools. *(HTTP `GET /whoami` exists as an identity helper; there is no `whoami` MCP tool.)*

#### Request Management Tools

**Validates: Requirements 10.1, 10.2, 10.3, 10.4**

##### `create_request`
- **Tags**: `case_worker`, `requests`, `write`
- **Description**: Create a new `Pending` assistance request for a participant (*no `idempotency_key` input accepted — derived server-side as `req-<sha256[:32]>`*)
- **Authorization**: `case_worker` only
- **Input Schema**:
  ```json
  {
    "participant_id": "integer (required)",
    "fund_id": "integer (required)",
    "category": "string (required: rent | utilities | transportation | other)",
    "purpose": "string (required, 3-300 non-whitespace chars)",
    "amount_usd": "string (required, positive USD decimal string, max 2 decimal places)"
  }
  ```
- **Output Schema**:
  ```json
  {
    "request": {
      "id": "integer",
      "nonprofit_id": "integer",
      "participant_id": "integer",
      "fund_id": "integer",
      "idempotency_key": "string (req-<sha256[:32]>)",
      "category": "string",
      "purpose": "string",
      "amount_usd": "string (e.g. $300.00)",
      "status": "Pending",
      "created_by_staff_id": "integer",
      "created_at": "ISO8601 UTC timestamp"
    }
  }
  ```
- **Side Effects**: Inserts `assistance_requests` row (`Pending`) and `request_created` audit event; does not reserve funds
- **Errors**: `VALIDATION_ERROR`, `FORBIDDEN_ROLE`, `NOT_FOUND`, `REQUEST_ALREADY_EXISTS`

##### `approve_request`
- **Tags**: `program_manager`, `requests`, `write`
- **Description**: Atomically approve a `Pending` request and reserve funds (idempotent on already-`Approved` requests)
- **Authorization**: `program_manager` only
- **Input Schema**:
  ```json
  {
    "request_id": "integer (required)"
  }
  ```
- **Output Schema**:
  ```json
  {
    "request": "RequestOut",
    "fund_summary": "FundSummaryOut"
  }
  ```
- **Side Effects**: Transitions request to `Approved`, sets `decided_by_staff_id`/`decided_at`, increases derived `committed_usd`, reduces `available_usd`, appends `request_approved` audit event (skipped on idempotent replay)
- **Errors**: `INVALID_STATE_TRANSITION`, `INSUFFICIENT_FUNDS`, `FORBIDDEN_ROLE`, `NOT_FOUND`

##### `reject_request`
- **Tags**: `program_manager`, `requests`, `write`
- **Description**: Reject a `Pending` assistance request without affecting fund balances
- **Authorization**: `program_manager` only
- **Input Schema**:
  ```json
  {
    "request_id": "integer (required)",
    "reason": "string (optional, max 300 chars)"
  }
  ```
- **Output Schema**:
  ```json
  {
    "request": "RequestOut"
  }
  ```
- **Side Effects**: Transitions request to `Rejected`, records `decided_by_staff_id`/`decided_at`/`rejection_reason`, appends `request_rejected` audit event
- **Errors**: `INVALID_STATE_TRANSITION`, `FORBIDDEN_ROLE`, `NOT_FOUND`

##### `record_payment`
- **Tags**: `finance_staff`, `payments`, `write`
- **Description**: Record a simulated full-amount payment once for an `Approved` request
- **Authorization**: `finance_staff` only
- **Input Schema**:
  ```json
  {
    "request_id": "integer (required)",
    "reference_code": "string (optional, max 64 chars)"
  }
  ```
- **Output Schema**:
  ```json
  {
    "request": "RequestOut",
    "payment": "PaymentOut",
    "fund_summary": "FundSummaryOut"
  }
  ```
- **Side Effects**: Inserts `payments` row, transitions request to `Paid`, moves amount from `committed_usd` to `paid_usd` (`available_usd` unchanged), appends `payment_recorded` audit event
- **Errors**: `PAYMENT_ALREADY_RECORDED`, `INVALID_STATE_TRANSITION`, `FORBIDDEN_ROLE`, `NOT_FOUND`

#### Query Tools

**Validates: Requirements 10.5, 10.6, 11.1-11.5**

All query tools are tagged `all_staff`, `read` (plus domain tag) and strictly scoped to `current_staff.nonprofit_id`:

##### `get_request`
- **Description**: Retrieve details for a specific request and its payment record (if paid)
- **Input Schema**: `{ "request_id": "integer (required)" }`
- **Output Schema**: `{ "request": "RequestOut", "payment": "PaymentOut | null" }`

##### `list_requests`
- **Description**: List requests with optional filters
- **Input Schema**: `{ "status": "string (optional)", "fund_id": "integer (optional)", "participant_id": "integer (optional)" }`
- **Output Schema**: `{ "requests": ["RequestOut"] }`

##### `get_participant`
- **Description**: Retrieve participant details
- **Input Schema**: `{ "participant_id": "integer (required)" }`
- **Output Schema**: `{ "participant": "ParticipantOut" }`

##### `list_participants`
- **Description**: List or search participants in the caller's nonprofit
- **Input Schema**: `{ "query": "string (optional)" }`
- **Output Schema**: `{ "participants": ["ParticipantOut"] }`

##### `get_fund`
- **Description**: Retrieve fund details including live USD balances
- **Input Schema**: `{ "fund_id": "integer (required)" }`
- **Output Schema**: `{ "fund": "FundSummaryOut" }`

##### `list_funds`
- **Description**: List all grant funds and live USD balances for the caller's nonprofit
- **Input Schema**: None
- **Output Schema**: `{ "funds": ["FundSummaryOut"] }`

##### `get_fund_summary`
- **Description**: Get aggregated fund totals and per-fund balance breakdowns
- **Input Schema**: `{ "fund_id": "integer (optional)" }`
- **Output Schema**: `{ "totals": "FundTotalsOut", "funds": ["FundSummaryOut"] }`

##### `list_audit_events`
- **Description**: List immutable append-only audit events in the caller's nonprofit
- **Input Schema**: `{ "request_id": "integer (optional)", "action": "string (optional)", "limit": "integer (optional, default 50)" }`
- **Output Schema**: `{ "audit_events": ["AuditEventOut"] }`

## Authorization

### Identity & RBAC Design

**Validates: Requirements 2.1-2.5, 3.1-3.6**

- `resolve_staff_identity(db_session, raw_staff_code)` ([app/auth/identity.py](../../../app/auth/identity.py)) performs an exact lookup on `staff.staff_code` via `StaffRepository` (`case_worker_1`, `program_manager_1`, `finance_staff_1`, `case_worker_2`, `program_manager_2`, `finance_staff_2`).
- `resolve_jwt_identity(...)` ([app/auth/jwt_auth.py](../../../app/auth/jwt_auth.py)) validates Bearer JWT `sub` when `AUTH_MODE=jwt` and resolves the DB record, ignoring forged token claims.
- `require_roles(current_staff, *allowed_roles)` raises `ForbiddenRoleError` (`403 FORBIDDEN_ROLE`) when the caller's DB role is not permitted.
- Every `FundingRepository` query filters explicitly by `current_staff.nonprofit_id`; cross-tenant lookups return `NotFoundError` (`404 NOT_FOUND`).

#### Permission Matrix

| Operation | `case_worker` | `program_manager` | `finance_staff` |
| :--- | :---: | :---: | :---: |
| `create_request` | ✅ | ❌ | ❌ |
| `approve_request` | ❌ | ✅ | ❌ |
| `reject_request` | ❌ | ✅ | ❌ |
| `record_payment` | ❌ | ❌ | ✅ |
| `get_request` / `list_requests` | ✅ | ✅ | ✅ |
| `get_participant` / `list_participants` | ✅ | ✅ | ✅ |
| `get_fund` / `list_funds` / `get_fund_summary` | ✅ | ✅ | ✅ |
| `list_audit_events` | ✅ | ✅ | ✅ |
| HTTP `GET /whoami` | ✅ | ✅ | ✅ |

## Business Logic

### Request State Machine

**Validates: Requirements 4.1-4.5, 5.1-5.5, 7.1-7.6**

```text
                    ┌─────────┐
                    │ Pending │ (initial state)
                    └────┬────┘
                         │
              ┌──────────┴──────────┐
              │                     │
      approve_request        reject_request
              │                     │
              ▼                     ▼
        ┌──────────┐ ↺        ┌──────────┐
        │ Approved │(idem.)   │ Rejected │ (terminal)
        └────┬─────┘          └──────────┘
             │
      record_payment
             │
             ▼
        ┌──────┐
        │ Paid │ (terminal)
        └──────┘
```

**Allowed Transitions**:
- `Pending → Approved` (requires `available_usd >= amount_usd`)
- `Approved → Approved` (idempotent replay — no second reservation, timestamp mutation, or duplicate audit row)
- `Pending → Rejected` (no fund impact)
- `Approved → Paid` (moves full amount from `committed_usd` → `paid_usd`; `available_usd` unchanged)

**Forbidden Transitions**:
- Any transition from `Rejected` or `Paid` (`INVALID_STATE_TRANSITION`)
- `Approved → Rejected` (`INVALID_STATE_TRANSITION`)
- Direct `Pending → Paid` (`INVALID_STATE_TRANSITION`)
- Repeated `record_payment` (`PAYMENT_ALREADY_RECORDED`)

### Fund Balance Logic

**Validates: Requirements 6.1-6.5, 7.3-7.5, 8.1-8.5**

```text
committed_usd = SUM(assistance_requests.amount_usd WHERE status = 'Approved')
paid_usd      = SUM(payments.amount_usd)
available_usd = funds.allocated_usd - committed_usd - paid_usd
```
`get_all_fund_balances()` uses 2 batched `GROUP BY` queries (no N+1).

#### Invariant Check
```python
assert committed_usd + paid_usd + available_usd == allocated_usd
assert available_usd >= Decimal("0.00")
```

### Automatic Content-Based Idempotency

**Validates: Requirements 4.3, 4.4**

Implemented in [app/services/request_service.py](../../../app/services/request_service.py):
```python
def build_request_idempotency_key(
    *, nonprofit_id, participant_id, fund_id, category, purpose, amount_usd
) -> str:
    canonical_payload = json.dumps(
        {
            "nonprofit_id": nonprofit_id,
            "participant_id": participant_id,
            "fund_id": fund_id,
            "category": category.strip().lower(),
            "purpose": " ".join(purpose.split()).lower(),
            "amount_usd": f"{amount_usd.quantize(USD_QUANTUM):.2f}",
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"req-{hashlib.sha256(canonical_payload.encode('utf-8')).hexdigest()[:32]}"
```
Duplicate submissions (including concurrent races hitting `IntegrityError`) raise `RequestAlreadyExistsError` (`409`, `"Request already exists."`, `details.existing_request_id`).

### Monetary Arithmetic

**Validates: Requirements 9.1-9.4**

#### Storage
- All amounts stored as positive `NUMERIC(12, 2)` USD columns in PostgreSQL (`CHECK > 0`) — zero `*_cents` columns

#### Validation & Formatting
- `parse_usd_amount()` in `app/schemas/common.py` validates decimal strings (max 2 decimal places, `0 < amount <= $1,000,000.00`), rejects floats/booleans/negatives/zero, and returns quantized `Decimal("0.01")`
- `format_usd()` formats all external outputs strictly as USD strings (e.g., `"$300.00"`)

## Error Handling

**Validates: Requirements 15.1-15.4**

### Error Types (`app/auth/errors.py` & `app/error_handler.py`)

| Class | Code | HTTP | Purpose |
| :--- | :--- | :---: | :--- |
| `IdentityMissingError` | `IDENTITY_MISSING` | `401` | Missing `STAFF_ID` / `X-Staff-Id` |
| `IdentityUnknownError` | `IDENTITY_UNKNOWN` | `401` | Unknown `staff_code` or raw integer |
| `InvalidTokenError` | `INVALID_TOKEN` | `401` | Invalid/expired Bearer JWT |
| `ForbiddenRoleError` | `FORBIDDEN_ROLE` | `403` | Caller role not permitted |
| `NotFoundError` | `NOT_FOUND` | `404` | Missing or cross-nonprofit record |
| `InvalidStateTransitionError` | `INVALID_STATE_TRANSITION` | `409` | Disallowed lifecycle transition |
| `InsufficientFundsError` | `INSUFFICIENT_FUNDS` | `409` | `available_usd < amount_usd` |
| `PaymentAlreadyRecordedError` | `PAYMENT_ALREADY_RECORDED` | `409` | Duplicate payment attempt |
| `RequestAlreadyExistsError` | `REQUEST_ALREADY_EXISTS` | `409` | Duplicate `create_request` payload |
| `IdempotencyConflictError` | `IDEMPOTENCY_KEY_CONFLICT` | `409` | Reserved error class (unused by `create_request`) |
| `ValidationDomainError` | `VALIDATION_ERROR` | `422` | Unexpected/injected args or domain validation |
| `AuthConfigError` | `AUTH_CONFIG_ERROR` | `500` | Missing JWT key/secret |

### Error Response Format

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

### Atomicity Guarantee

- All state-changing operations run inside `begin_transaction(self.db_session)`
- Failed operations roll back atomically (no partial updates or stray audit events)
- Unexpected exceptions log full tracebacks to `stderr` only and return safe `INTERNAL_ERROR` (`500`)

## Testing Strategy

**Validates: Requirements 16.1-16.5**

### Test Organization

#### `tests/test_service.py`
- Full lifecycle and exact USD math, rejections, insufficient funds (incl. `$9,800.00` vs `$9,700.00`)
- Automatic `idempotency_key` deduplication, rejected client-supplied key, and extra permission fields
- Role restrictions, cross-nonprofit isolation, missing/unknown identity handling
- Append-only audit events and tenant isolation
- Live PostgreSQL concurrency tests (competing approvals + duplicate creates)

#### `tests/test_api.py`
- Health endpoint and auth failures
- Full HTTP lifecycle and cross-tenant protection
- OpenAPI tags, absence of `idempotency_key` in `CreateRequestExternalInput`, and centralized error responses (HTTP + unexpected/unknown MCP tool)

#### `tests/test_jwt_auth.py`
- Valid Bearer JWT maps `sub` to server-side `staff.staff_code` and ignores forged claims
- Missing, malformed, expired, and invalid tokens rejected with `INVALID_TOKEN`

#### `tests/test_mcp_e2e.py`
- Real `stdio` FastMCP client/server end-to-end lifecycle test

### Concurrent Approval Test

`test_competing_concurrent_approvals_cannot_overspend` in `tests/test_service.py`:
```python
def test_competing_concurrent_approvals_cannot_overspend(session_factory):
    # Setup: Fund 2 ($2,500.00), two pending requests for $2,000.00 each
    # Execute: Approve both requests concurrently with threading.Barrier(2)
    # Verify: sorted outcomes == ["approved", "insufficient_funds"]
    # Verify: committed_usd == "$2,000.00" and available_usd == "$500.00"
```

### End-to-End MCP Test

`test_mcp_stdio_end_to_end_lifecycle` in `tests/test_mcp_e2e.py` spawns `python -m app.mcp.server` over `stdio` across fixture identities and verifies tool discovery (12 tools), validation, duplicate blocking, RBAC, approval, payment, and tenant-isolated audit events.

## Production Security Considerations

**Note**: This repository already implements opt-in Bearer JWT verification (`AUTH_MODE=jwt` via `PyJWT`), PostgreSQL 16 with row-level locking, and append-only audit events. Hosted OAuth 2.1 Authorization Server / IdP infrastructure remains out of scope.

### OAuth Integration Architecture

#### Authentication Flow
1. MCP/HTTP client presents `Authorization: Bearer <jwt>` obtained from an external OAuth 2.1 / OIDC provider
2. Server verifies signature (`JWT_PUBLIC_KEY` or `JWT_SECRET`), `exp`, `iss`, and `aud`
3. Server extracts `sub` and resolves `staff.staff_code` strictly against PostgreSQL, ignoring forged role/nonprofit token claims

#### Authorization Architecture
```text
Client + Bearer Token → Auth Middleware (JWT verify) → StaffRepository (DB role & nonprofit) → RBAC Guards → Service Layer + PostgreSQL
```

#### Token Claims Mapping
- `sub` → matched strictly against `staff.staff_code`
- Role and `nonprofit_id` are loaded from PostgreSQL (never trusted from unsigned or client-forged claims)

#### Security Controls
1. **Token Security**: Asymmetric keys (`RS256`/`ES256`), short-lived tokens, strict issuer/audience checks
2. **Multi-Tenancy**: Explicit `nonprofit_id` filtering in every repository query; cross-tenant lookups return `404 NOT_FOUND`
3. **Rate Limiting**: Per-token/per-IP limits on write operations at the edge/gateway
4. **Audit Logging**: Immutable `audit_events` row in the same transaction as every committed state change
5. **TLS Requirements**: HTTPS termination in front of any remotely hosted HTTP adapter

## Open Questions and Assumptions

### Open Questions for Business
1. **Rejected Request Handling**: Must case workers create a new request instead of editing a rejected one?
   - **Assumption**: New request required (simpler immutable lifecycle)
2. **Fund Exhaustion**: Should request creation be blocked when a fund is fully committed?
   - **Assumption**: Allow `Pending` creation; block at `approve_request` with `INSUFFICIENT_FUNDS`
3. **Audit Trail Scope**: Should failed attempts be stored in `audit_events`?
   - **Assumption**: Committed state transitions only; denials/errors logged to `stderr`
4. **Multi-Fund Requests**: Can one request draw from multiple funds?
   - **Assumption**: No — one request maps to one fund

### Technical Assumptions
1. **Database**: PostgreSQL 16 (`docker-compose.yml`), no SQLite fallback
2. **Locale**: US nonprofits, USD only, `NUMERIC(12, 2)`
3. **Identity**: 6 seeded `staff_code` accounts for fixture testing; opt-in `AUTH_MODE=jwt` for HTTP Bearer tokens
4. **Deployment**: Local `stdio` MCP server + optional local FastAPI HTTP adapter

## Implementation Notes

### Technology Stack
- **Language**: Python `3.12` (`.venv` via `uv`)
- **MCP Framework**: `fastmcp==4.2.12`
- **HTTP Adapter**: `FastAPI` + `uvicorn`
- **Database**: PostgreSQL 16 + `pgAdmin 4` (`docker-compose.yml`)
- **ORM / Driver**: `SQLAlchemy 2.1` + `psycopg[binary]==3.3.11`
- **Auth**: Fixture `staff_code` (`AUTH_MODE=fixture`) + opt-in `PyJWT` (`AUTH_MODE=jwt`)
- **Quality / Testing**: `pytest`, `pytest-cov`, `ruff`, `mypy`

### Project Structure
```text
app/
├── main.py                 # FastAPI adapter, Swagger auth & 8 role-based tags
├── config.py               # Single load_dotenv(), Settings & stderr-only logging
├── error_handler.py        # Shared canonical error translator (HTTP + FastMCP)
├── database/               # session.py & seed.py
├── models/                 # 1 ORM entity per module (integer PKs, NUMERIC USD)
├── schemas/                # Domain-split Pydantic v2 schemas
├── repositories/           # funding.py (SELECT ... FOR UPDATE) & staff.py
├── services/               # mappers, audit, directory, request, payment, facade, runner
├── auth/                   # errors.py, jwt_auth.py, identity.py
└── mcp/                    # tools.py (12 @mcp_server.tool) & server.py
scripts/                    # seed_reset.py & demo.py
tests/                      # conftest, test_service, test_api, test_jwt_auth, test_mcp_e2e
```

### Development Workflow
1. Add/update SQLAlchemy models (`app/models/`) and constraints
2. Add/update domain-split Pydantic schemas (`app/schemas/`)
3. Update repositories (`app/repositories/`) with tenant scoping and locking
4. Implement business logic and audit writes in `app/services/`
5. Register/update FastMCP tools (`app/mcp/tools.py`) and FastAPI routes (`app/main.py`)
6. Run `ruff`, `mypy`, `pytest -v`, and `python -m scripts.demo`

### Verification Gates

- [x] Auto-increment integer PKs/FKs across all 7 tables + unique `staff.staff_code`
- [x] Exact USD `NUMERIC(12, 2)` + Python `Decimal` across all layers (zero `*_cents` in `app/` or `scripts/`)
- [x] `idempotency_key` absent from Swagger/API/MCP inputs; auto-derived server-side (`REQUEST_ALREADY_EXISTS` on duplicate)
- [x] Top-level `error.message` surfaces `"Amount must be greater than zero."`
- [x] 12 role-tagged MCP tools (no `whoami` MCP tool) + 8 role-based Swagger `OPENAPI_TAGS`
- [x] `SELECT ... FOR UPDATE` concurrent approval + concurrent duplicate create tests pass live on PostgreSQL 16
- [x] `ruff check .`, `ruff format --check .` (`54 files already formatted`), `mypy app` (`42 source files` clean)
- [x] `pytest -v`: **`45 passed in 57.03s`**
- [x] `python -m scripts.demo`: **`=== ALL DEMO CASES PASSED ===`** (`32s`)

This design provides a complete, verified blueprint of the Community Bridge Emergency Assistance Funding MCP Server.
