# Requirements Document

## Introduction

### Purpose
This document specifies the requirements for the **Community Bridge Emergency Assistance Funding MCP Server** — a headless application that enables case workers, program managers, and finance staff to manage emergency assistance requests, track grant fund allocations, record simulated payments, and inspect immutable audit trails through MCP-compatible AI assistants and an optional FastAPI HTTP adapter.

### Background
Community Bridge, a nonprofit organization, helps participants with essential expenses such as rent, utilities, and transportation. The organization receives grant funding with fixed allocations per fund and needs to track committed, paid, and available amounts accurately. Currently tracked in spreadsheets, these workflows are exposed through a headless MCP server built with third-party **`fastmcp==4.2.12`**, **FastAPI**, **SQLAlchemy**, and **PostgreSQL 16**.

### Scope
This specification covers:
- Multi-tenant emergency assistance request management (nonprofit `1` Community Bridge, nonprofit `2` Harborview Family Aid)
- Auto-increment **integer IDs** (`1, 2, 3...`) across all 7 tables
- Server-side identity resolution via unique `staff.staff_code` (`<role>_<nonprofit_id>`, default `AUTH_MODE=fixture`; opt-in HTTP `AUTH_MODE=jwt`)
- Role-based access control for three staff roles (`case_worker`, `program_manager`, `finance_staff`)
- Fund allocation tracking in exact USD (`NUMERIC(12, 2)` / `Decimal`) with derived balances and PostgreSQL **`SELECT ... FOR UPDATE`** row-level locking
- State-based request workflow (`Pending → Approved/Rejected`, `Approved → Paid`) with server-derived `idempotency_key` (`req-<sha256>`) blocking duplicate creations (`409 REQUEST_ALREADY_EXISTS`) and idempotent `approve_request`
- Append-only `audit_events` trail written atomically inside each business transaction
- MCP server interface over `stdio` using third-party `fastmcp==4.2.12` (12 tools with role-based `tags`, `show_banner=False`, logs strictly to `stderr`)
- FastAPI HTTP adapter sharing the exact same service layer, centralized error translator, named Swagger auth schemes, and 8 role-based `OPENAPI_TAGS`
- Centralized `.env` loading (`load_dotenv(ENV_FILE, override=False)`) once in `app/config.py`
- Persistent storage with **PostgreSQL 16** plus **pgAdmin 4** GUI (`http://localhost:5050`, `docker-compose.yml`)
- Repeatable synthetic seed/reset CLI (`python -m scripts.seed_reset`) separate from server startup
- Automated Pytest verification suite (**45/45** passing live against PostgreSQL 16) and comprehensive 11-group LLM-free demo script (`python -m scripts.demo`)

### Out of Scope
- Frontend/UI development
- Real banking or payment provider integration
- Hosted OAuth 2.1 Authorization Server / IdP infrastructure (production OAuth design documented in `design.md`)
- Remote hosting or cloud deployment
- Custom AI agents or hosted language model integration
- MCP resources and prompts (tools only)
- Participant intake and grant applications
- Partial payments, cancellations, refunds, or external payment failures
- Background task queues (Celery/RQ/BackgroundTasks) or SQLite fallbacks

## Glossary

- **Participant**: An existing individual eligible for emergency assistance within a nonprofit organization
- **Fund**: A grant-funded allocation with a fixed positive USD budget (`NUMERIC(12, 2)`) owned by one nonprofit
- **Request (`AssistanceRequest`)**: An immutable assistance request submitted by a case worker specifying participant, fund, category, purpose, and exact USD amount (`NUMERIC(12, 2)` / `Decimal`)
- **Staff Code (`staff_code`)**: Unique human-readable login key formatted `<role>_<nonprofit_id>` (e.g., `case_worker_1`) sent in `STAFF_ID` / `X-Staff-Id` / JWT `sub` and verified strictly against the database
- **Case Worker (`case_worker`)**: Staff role authorized to submit assistance requests and read nonprofit records
- **Program Manager (`program_manager`)**: Staff role authorized to approve or reject pending requests and read nonprofit records
- **Finance Staff (`finance_staff`)**: Staff role authorized to record simulated full-amount payments for approved requests and read nonprofit records
- **Nonprofit**: A tenant organization whose staff, participants, funds, requests, payments, and audit events are strictly isolated
- **MCP**: Model Context Protocol — a standard for integrating context and tools with AI assistants
- **Committed Amount**: Sum of `amount_usd` for `Approved` (unpaid) requests in a fund
- **Paid Amount**: Sum of `amount_usd` in `payments` for a fund
- **Available Amount**: Remaining budget available for new approvals (`allocated_usd - committed_usd - paid_usd`)
- **Idempotency Key**: Server-derived SHA-256 fingerprint (`req-<sha256[:32]>`) of canonical request fields (`nonprofit_id`, `participant_id`, `fund_id`, `category`, normalized `purpose`, `amount_usd`) — never accepted in request inputs
- **Audit Event (`AuditEvent`)**: Immutable append-only record written in the same transaction as every committed state transition

## Requirements

### Requirement 1: Multi-Tenant Data Isolation

**User Story**: As a nonprofit staff member, I need assurance that my organization's data is completely isolated from other nonprofits so that confidential participant, funding, and audit information remains private.

#### Acceptance Criteria

1.1 THE system SHALL store data for multiple nonprofit organizations in PostgreSQL with explicit integer `nonprofit_id` ownership on every domain entity.

1.2 THE system SHALL associate each staff member, participant, fund, request, payment, and audit event with exactly one nonprofit organization.

1.3 WHEN a staff member performs any operation, THE repository layer SHALL restrict all queries strictly to records belonging to the caller's `nonprofit_id`.

1.4 IF a staff member attempts to access or reference a record belonging to a different nonprofit, THEN THE system SHALL reject the operation with `NOT_FOUND` (`404`, preventing ID enumeration) and log the denial to `stderr`.

1.5 THE system SHALL prevent cross-nonprofit data leakage through list results, summaries, audit queries, or error messages.

### Requirement 2: Identity and Authentication

**User Story**: As a system operator, I need trusted server-side staff identity resolution (fixture mode and opt-in JWT mode) so that every operation runs under a verified database identity without trusting client-supplied role claims.

#### Acceptance Criteria

2.1 IN `AUTH_MODE=fixture` (default), THE system SHALL resolve caller identity from `STAFF_ID` (MCP) or `X-Staff-Id` (HTTP) via exact lookup on `staff.staff_code` in `StaffRepository`.

2.2 IN `AUTH_MODE=jwt` (opt-in HTTP mode), THE system SHALL validate `Authorization: Bearer <jwt>` (signature, `exp`, `sub`, optional `iss`/`aud`) via `PyJWT` and resolve `sub` against `staff.staff_code` via `StaffRepository`.

2.3 IF caller identity is missing, malformed, expired, raw numeric (e.g., `"1"`), or unknown (e.g., `"program_manager_999"`), THEN THE system SHALL reject all operations with `IDENTITY_MISSING` (`401`), `IDENTITY_UNKNOWN` (`401`), or `INVALID_TOKEN` (`401`).

2.4 THE system SHALL read role and nonprofit strictly from the database record — NEVER parsing permissions from the `staff_code` string, JWT role claims, tool arguments, or prompts.

2.5 THE system SHALL load `.env` once in `app/config.py` (`override=False`) so explicit process/launcher `STAFF_ID` overrides (including empty string `""`) are respected.

### Requirement 3: Role-Based Authorization

**User Story**: As a nonprofit administrator, I need staff permissions restricted by role so that only authorized personnel can submit, approve, reject, or record payments for emergency assistance requests.

#### Acceptance Criteria

3.1 THE system SHALL support three staff roles: `case_worker`, `program_manager`, and `finance_staff`.

3.2 THE system SHALL allow all staff roles to read requests, participants, funds, summaries, audit events (and HTTP `GET /whoami`) within their nonprofit.

3.3 THE system SHALL allow only `case_worker` to call `create_request`.

3.4 THE system SHALL allow only `program_manager` to call `approve_request` and `reject_request`.

3.5 THE system SHALL allow only `finance_staff` to call `record_payment`.

3.6 IF a staff member attempts an operation outside their role permissions, THEN THE system SHALL reject the operation with `FORBIDDEN_ROLE` (`403`) indicating the required role(s).

### Requirement 4: Request Lifecycle Management & Automatic Idempotency

**User Story**: As a case worker, I need to submit immutable emergency assistance requests with automatic duplicate detection so that participants receive accurate support without duplicate entries.

#### Acceptance Criteria

4.1 WHEN a case worker calls `create_request`, THE system SHALL accept only `participant_id`, `fund_id`, `category`, `purpose`, and `amount_usd` (`CreateRequestExternalInput`, `extra="forbid"`).

4.2 WHEN a request is created, THE system SHALL set its initial status to `Pending`, record `created_by_staff_id` and UTC `created_at`, and SHALL NOT reserve any money.

4.3 THE system SHALL automatically compute a non-null `idempotency_key` (`req-<sha256[:32]>`) from `(nonprofit_id, participant_id, fund_id, category, normalized purpose, amount_usd)`. `idempotency_key` SHALL NOT be accepted in HTTP/MCP request inputs (passing it raises `422 VALIDATION_ERROR`).

4.4 IF an identical request payload (case- and extra-whitespace-insensitive on `purpose`) is submitted again within the same nonprofit, THEN THE system SHALL reject it with `REQUEST_ALREADY_EXISTS` (`409`, message `"Request already exists."`, `details.existing_request_id`).

4.5 THE system SHALL prevent editing requests after submission and assign auto-increment integer IDs via PostgreSQL.

### Requirement 5: Request Approval Workflow

**User Story**: As a program manager, I need to approve or reject pending requests with safe idempotent approval replay so that I can authorize assistance based on participant need and fund availability.

#### Acceptance Criteria

5.1 WHEN a program manager approves a `Pending` request, THE system SHALL transition status from `Pending` to `Approved`.

5.2 WHEN a program manager re-approves an already-`Approved` request, THE system SHALL respond idempotently with the existing approved request and current fund summary (no second reservation, no timestamp mutation, no duplicate audit row).

5.3 WHEN a program manager rejects a `Pending` request, THE system SHALL transition status from `Pending` to `Rejected` with optional `reason`.

5.4 IF a request is in `Rejected` or `Paid` status during approval, or non-`Pending` during rejection, THEN THE system SHALL reject with `INVALID_STATE_TRANSITION` (`409`).

5.5 THE system SHALL record `decided_by_staff_id` and UTC `decided_at`.

### Requirement 6: Atomic Budget Reservation

**User Story**: As a program manager, I need the system to prevent overspending grant funds under concurrent approvals so that approved requests never exceed available budget.

#### Acceptance Criteria

6.1 WHEN a request is approved, THE system SHALL atomically check available funding and reserve the full `amount_usd` inside a PostgreSQL transaction (`begin_transaction`).

6.2 IF available funding is insufficient for the requested amount (e.g., `$9,800.00` requested when `$9,700.00` is available), THEN THE system SHALL roll back, reject with `INSUFFICIENT_FUNDS` (`409`), and leave the request `Pending`.

6.3 WHEN a request is approved, `committed_usd` SHALL increase by `amount_usd` and `available_usd` SHALL decrease by `amount_usd`.

6.4 THE system SHALL use PostgreSQL row-level locking (**`SELECT ... FOR UPDATE`**) on `assistance_requests` and `funds` rows during approval, rejection, and payment recording.

6.5 IF two approvals compete concurrently for the same fund such that only one fits, THEN PostgreSQL SHALL allow exactly one to succeed (`Approved`) and fail the other with `INSUFFICIENT_FUNDS`.

### Requirement 7: Payment Recording

**User Story**: As a finance staff member, I need to record simulated full-amount payments exactly once per approved request so that disbursed amounts are tracked and fund balances remain accurate.

#### Acceptance Criteria

7.1 WHEN finance staff calls `record_payment` on an `Approved` request, THE system SHALL insert a `payments` row for the full `amount_usd` and transition request status to `Paid`.

7.2 IF a request is in `Pending` or `Rejected` status, THEN THE system SHALL reject payment recording with `INVALID_STATE_TRANSITION` (`409`).

7.3 WHEN a payment is recorded, `committed_usd` SHALL decrease by `amount_usd` and `paid_usd` SHALL increase by `amount_usd`.

7.4 THE system SHALL NOT reduce `available_usd` a second time during payment recording.

7.5 THE system SHALL allow payment to succeed exactly once per request; retries SHALL fail with `PAYMENT_ALREADY_RECORDED` (`409`), backed by `UNIQUE(request_id)`.

7.6 THE system SHALL record `recorded_by_staff_id`, `reference_code`, and UTC `paid_at`.

### Requirement 8: Fund Balance Calculations

**User Story**: As a staff member, I need dynamically derived and accurate fund balances so that I always know how much money is allocated, committed, paid, and available.

#### Acceptance Criteria

8.1 THE system SHALL derive `available_usd` dynamically as `allocated_usd - committed_usd - paid_usd`.

8.2 THE system SHALL derive `committed_usd` as `SUM(amount_usd)` of `Approved` requests for the fund.

8.3 THE system SHALL derive `paid_usd` as `SUM(amount_usd)` of rows in `payments` for the fund.

8.4 THE system SHALL maintain `committed_usd + paid_usd + available_usd == allocated_usd` and `available_usd >= Decimal("0.00")` at all times.

8.5 WHEN rejecting a `Pending` request, THE system SHALL leave all fund balances unchanged.

### Requirement 9: Exact USD Monetary Arithmetic

**User Story**: As a finance staff member, I need all monetary amounts stored and computed in exact USD decimals so that rounding errors and floating-point drift never occur.

#### Acceptance Criteria

9.1 THE system SHALL store all monetary amounts as positive `NUMERIC(12, 2)` USD values in PostgreSQL (`CHECK > 0`) — zero `*_cents` columns.

9.2 THE system SHALL validate external USD decimal strings via `parse_usd_amount` (`app/schemas/common.py`) returning quantized Python `Decimal("0.01")` (`0 < amount <= $1,000,000.00`, max 2 decimal places).

9.3 THE system SHALL reject `0`, `"0.00"`, negatives, >2 decimal places, floats, booleans, and invalid strings with `VALIDATION_ERROR` (`422`), surfacing `"Amount must be greater than zero."` directly in `error.message` for non-positive amounts.

9.4 THE system SHALL format all external monetary outputs strictly as USD display strings (e.g., `"$300.00"`, zero `*_cents` keys).

### Requirement 10: MCP Tool Interface - Request Management

**User Story**: As an MCP client, I need discoverable and role-tagged tools for managing assistance requests so that AI assistants can create, approve, reject, pay, and inspect requests safely.

#### Acceptance Criteria

10.1 THE system SHALL expose `create_request` accepting `participant_id: int`, `fund_id: int`, `category: str`, `purpose: str`, and `amount_usd: str` (no `idempotency_key` input).

10.2 THE system SHALL expose `approve_request` accepting `request_id: int`.

10.3 THE system SHALL expose `reject_request` accepting `request_id: int` and optional `reason: str`.

10.4 THE system SHALL expose `record_payment` accepting `request_id: int` and optional `reference_code: str`.

10.5 THE system SHALL expose `get_request` accepting `request_id: int` and returning request details plus optional payment record.

10.6 THE system SHALL expose `list_requests` accepting optional `status`, `fund_id: int`, and `participant_id: int` filters.

10.7 THE system SHALL validate all arguments strictly using domain-split Pydantic v2 models (`app/schemas/`) and reject unexpected extra keys via `ToolGuardAndErrorMiddleware`.

10.8 THE system SHALL tag every MCP tool by role, domain, and access type.

### Requirement 11: MCP Tool Interface - Lookups, Summaries & Audit

**User Story**: As an MCP client, I need tools to look up participants, funds, summaries, and audit events so that AI assistants can answer staffing and compliance questions within the caller's nonprofit.

#### Acceptance Criteria

11.1 THE system SHALL expose `get_participant` (`participant_id: int`) and `list_participants` (optional `query`) scoped to the caller's nonprofit.

11.2 THE system SHALL expose `get_fund` (`fund_id: int`) and `list_funds` returning live USD balances scoped to the caller's nonprofit.

11.3 THE system SHALL expose `get_fund_summary` (optional `fund_id: int`) returning nonprofit totals and per-fund balance breakdowns.

11.4 THE system SHALL expose `list_audit_events` (optional `request_id: int`, `action`, `limit`) returning immutable audit records for the caller's nonprofit.

11.5 `whoami` SHALL be exposed strictly as HTTP `GET /whoami` (not as an MCP tool).

### Requirement 12: Persistent Storage (PostgreSQL 16)

**User Story**: As a system operator, I need durable PostgreSQL 16 storage with connection pooling and a local GUI so that data persists reliably across restarts and can be inspected easily.

#### Acceptance Criteria

12.1 THE system SHALL use **PostgreSQL 16** exclusively (`docker-compose.yml`, `psycopg[binary]==3.3.11`) with no SQLite fallback.

12.2 THE system SHALL use SQLAlchemy 2.1 ORM with connection pooling (`pool_pre_ping=True`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`) and auto-increment integer PKs on all 7 tables.

12.3 THE system SHALL provide a pre-configured **pgAdmin 4** GUI container (`http://localhost:5050`, `docker/pgadmin-servers.json`).

12.4 THE system SHALL enforce referential integrity and business invariants using foreign keys, `CHECK` constraints, and `UNIQUE` constraints.

### Requirement 13: Seed Data and Reset

**User Story**: As a system operator, I need a repeatable database reset and seed command separate from server startup so that demonstrations and tests run against consistent fixture data.

#### Acceptance Criteria

13.1 THE system SHALL provide a repeatable reset CLI (`python -m scripts.seed_reset`) separate from normal server startup.

13.2 WHEN executed, THE reset command SHALL drop all tables, recreate the schema, and seed deterministic synthetic fixtures using auto-increment IDs.

13.3 THE seed data SHALL include two nonprofits: `1` (**Community Bridge**) and `2` (**Harborview Family Aid**).

13.4 EACH nonprofit SHALL have three staff members (`case_worker_1..finance_staff_1`, `case_worker_2..finance_staff_2`), participants (`1..3` in nonprofit `1`; `4..5` in nonprofit `2`), and grant funds (`$10,000.00` & `$2,500.00` in nonprofit `1`; `$5,000.00` in nonprofit `2`).

13.5 Nonprofit `2` SHALL include one pre-approved seed request (`id = 1`, `$400.00`) for immediate cross-tenant isolation testing.

### Requirement 14: MCP Protocol Compliance

**User Story**: As an MCP client developer, I need the server to comply with MCP protocol standards over `stdio` so that any compliant AI assistant or inspector can connect reliably.

#### Acceptance Criteria

14.1 THE system SHALL communicate using JSON-RPC over `stdio` transport.

14.2 THE system SHALL implement the server using third-party **`fastmcp==4.2.12`** (`FastMCP`, `@mcp_server.tool()`, `Middleware.on_call_tool`).

14.3 THE system SHALL expose all **12 tools** via MCP tool discovery with clear descriptions, role tags, and typed parameter schemas.

14.4 THE system SHALL run with `show_banner=False`, `strict_input_validation=True`, and `mask_error_details=True`.

14.5 THE system SHALL route all application logs strictly to `stderr`, never polluting `stdout`.

### Requirement 15: Centralized Error Handling and Validation

**User Story**: As a staff member, I need clear, consistent, and safe error responses across both MCP and HTTP interfaces so that failures are actionable without exposing internals.

#### Acceptance Criteria

15.1 THE system SHALL translate all errors (`AppError`, `ValidationError`, `RequestValidationError`, `StarletteHTTPException`, and unexpected `Exception`) through `app/error_handler.py:translate_exception(...)`.

15.2 Every error response SHALL follow `{"success": false, "error": {"code", "message", "details"}}`.

15.3 Validation errors SHALL surface clean specific messages directly in `error.message` (stripping Pydantic's `"Value error, "` prefix).

15.4 Failed operations SHALL roll back atomically, and unexpected exceptions SHALL log full tracebacks to `stderr` while returning safe `INTERNAL_ERROR` (`500`).

### Requirement 16: Testing and Verification

**User Story**: As a developer, I need comprehensive automated tests and an LLM-free demo script so that lifecycle rules, security boundaries, concurrency safety, and MCP compliance are continuously verified.

#### Acceptance Criteria

16.1 THE test suite SHALL cover lifecycle math, rejections, insufficient funds (incl. `$9,800.00` vs `$9,700.00`), automatic content-based `idempotency_key` deduplication (`REQUEST_ALREADY_EXISTS`), rejection of client-supplied `idempotency_key`, idempotent `approve_request`, and payment retry protection.

16.2 THE test suite SHALL cover RBAC, cross-nonprofit isolation, `staff_code` resolution (rejecting raw numeric `"1"` and unknown codes), opt-in JWT validation (ignoring forged claims), strict USD validation (`"Amount must be greater than zero."`), and extra-field rejection.

16.3 THE test suite SHALL cover Swagger OpenAPI auth schemes, 8 role-based tags, absence of `idempotency_key` in `CreateRequestExternalInput`, and centralized HTTP (`404`/`405`/`500`) / MCP (`NOT_FOUND`/`INTERNAL_ERROR`) errors.

16.4 THE test suite SHALL verify concurrent competing approvals and concurrent duplicate creates live against PostgreSQL 16.

16.5 THE test suite SHALL include a real `stdio` end-to-end test (`tests/test_mcp_e2e.py`) and an 11-group demo script (`scripts/demo.py`).

### Requirement 17: Append-Only Audit Trail & Clean Layer Boundaries

**User Story**: As a compliance reviewer and maintainer, I need an immutable transaction-coupled audit trail and clean architectural boundaries so that every state change is traceable and the codebase remains maintainable.

#### Acceptance Criteria

17.1 THE system SHALL append an `audit_events` row inside the same transaction for every `request_created`, `request_approved`, `request_rejected`, and `payment_recorded` event.

17.2 `FundingRepository` SHALL provide only append and read operations for `audit_events` (no update or delete).

17.3 `app/mcp/` and `app/main.py` SHALL contain zero business logic and zero direct database access; `app/auth/` SHALL contain zero direct SQL queries.

17.4 ORM models (`app/models/`), Pydantic schemas (`app/schemas/`), and services (`app/services/`) SHALL be split into focused modules with zero circular imports.
