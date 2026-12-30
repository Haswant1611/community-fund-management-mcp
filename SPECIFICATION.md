# Emergency Assistance Funding — Specification

> **Document Version:** `2.5` (Current Implementation — Initial `v1.0` baseline preserved in Revision Log)  
> **Status:** Implemented & Verified Against Live PostgreSQL 16 (**`45/45` pytest tests passing**, **`scripts/demo.py` ALL DEMO CASES PASSED**; see [docs/TRACEABILITY.md](docs/TRACEABILITY.md))  
> **Target Deliverable:** Bonterra Engineering Take-Home — Headless MCP Server  
> **Active Work Budget:** 3 hours total (spec, AI-assisted implementation, testing, verification)

---

## 1. Business Case & Overview

**Community Bridge** is a nonprofit that helps participants cover essential expenses (rent, utilities, and transportation) using fixed-allocation grant funds. Today, assistance requests and payments are tracked in spreadsheets.

This project provides a **headless, local `stdio` MCP server** (plus an optional **FastAPI** HTTP adapter sharing the exact same service layer) backed by persistent **PostgreSQL 16** storage (with **pgAdmin 4** GUI) so staff—through AI assistants or MCP-compatible clients—can submit assistance requests, approve or reject them, record simulated payments, inspect immutable audit events, and check real-time fund balances (`allocated`, `committed`, `paid`, and `available`).

### Core Guarantees
1. **No overspending:** Approval atomically reserves the full amount only if sufficient available funds exist (`SELECT ... FOR UPDATE`).
2. **No duplicate financial effects:** `create_request` automatically derives a deterministic server-side `idempotency_key` (`req-<sha256>`) blocking duplicates (`409 REQUEST_ALREADY_EXISTS`); `approve_request` is idempotent on already-`Approved` requests; `record_payment` moves `committed` → `paid` exactly once (`UNIQUE(request_id)`).
3. **Strict access control & tenant isolation:** Every call resolves caller identity server-side via unique `staff.staff_code` (`<role>_<nonprofit_id>`) to a single role and nonprofit. Cross-nonprofit access is always denied (`NOT_FOUND`).
4. **Exact USD monetary math:** All amounts are stored and computed in exact USD dollars (`NUMERIC(12, 2)` in PostgreSQL / Python `Decimal`, zero `*_cents` columns or outputs, never floats).

---

## 2. Requirements

### Users & Core Workflows
- **Case Worker (`case_worker_1`, `case_worker_2`):** Looks up participants/funds, submits `Pending` assistance requests, reads records, summaries, and audit events.
- **Program Manager (`program_manager_1`, `program_manager_2`):** Reads records, summaries, and audit events; approves or rejects `Pending` requests.
- **Finance Staff (`finance_staff_1`, `finance_staff_2`):** Reads records, summaries, and audit events; records simulated full-amount payments for `Approved` requests.

### Goals
- Expose **12 discoverable MCP tools** over local `stdio` using third-party **`fastmcp==4.2.12`** (`FastMCP`, `@mcp_server.tool()`, `Middleware.on_call_tool`, `show_banner=False`, role-based `tags`).
- Enforce exact state transitions, atomic reservations, role permissions, nonprofit isolation, server-derived idempotency, clear validation messages, and canonical error envelopes.
- Persist data in **PostgreSQL 16** with auto-increment integer IDs (`1, 2, 3...`), `NUMERIC(12, 2)` USD columns, an append-only `audit_events` table, and a repeatable seed/reset CLI separate from server startup.
- Verify correctness via automated tests (service, auth, concurrency, FastAPI, JWT, and real `stdio` MCP E2E) plus an 11-group LLM-free MCP client demo script.

### Non-Goals (Out of Scope)
- Frontend/UI, participant intake, or grant application workflows.
- Real banking/payment processors, partial payments, cancellations, refunds, or external payment failures.
- Hosted OAuth Authorization Server / IdP, cloud deployment, or remote hosting (production OAuth design documented in Section 9).
- Custom AI agents, hosted LLM integration, MCP resources/prompts (tools only), or SQLite fallbacks.

### Assumptions
1. **Single currency:** USD only; stored as `NUMERIC(12, 2)`, computed as Python `Decimal("0.01")`, entered as decimal string (`amount_usd`), displayed as USD string (`"$300.00"`), ceiling `$1,000,000.00`.
2. **No request editing:** Once submitted, a request's participant, fund, category, purpose, and amount are immutable.
3. **Full-amount operations:** Approval reserves 100% of `amount_usd`; payment pays 100% of `amount_usd`.
4. **Cross-tenant responses:** Accessing another nonprofit's entity returns `NOT_FOUND` (`404`) externally (preventing ID enumeration) while logging the denial to `stderr`.
5. **Server-side identity:** Local identity is resolved via exact DB lookup on `staff.staff_code` from `STAFF_ID` (MCP) / `X-Staff-Id` (HTTP) in `AUTH_MODE=fixture`, or verified Bearer JWT `sub` in `AUTH_MODE=jwt`. Never parsed from headers, token role claims, tool arguments, or prompts.
6. **Clean `stdio` transport:** All application logs go strictly to `stderr`; `stdout` carries only MCP JSON-RPC frames (`show_banner=False`).
7. **Centralized env loading:** `load_dotenv(ENV_FILE, override=False)` executes once in `app/config.py`; all modules read typed settings via `get_settings()`.

### Open Questions (Summary)
Business questions and documented working assumptions (full list in [.hash/specs/community-bridge-funding/design.md](.hash/specs/community-bridge-funding/design.md#open-questions-and-assumptions)):
1. **Rejected request resubmission:** Must case workers submit a new request instead of editing a rejected one? *Assumption: Yes — immutable requests keep the state machine simple.*
2. **Fund exhaustion on creation:** Should `create_request` be blocked when a fund is fully committed? *Assumption: No — allow `Pending` creation; enforce balance at `approve_request` (`INSUFFICIENT_FUNDS`).*
3. **Audit trail scope for failures:** Should failed attempts be stored in `audit_events`? *Assumption: Committed state transitions only; denials/errors are logged to `stderr`.*
4. **Multi-fund requests:** Can a single request draw from multiple funds? *Assumption: No — one request maps to one fund.*

### Requirement IDs

| ID | Requirement | Priority |
| :--- | :--- | :--- |
| `REQ-01` | Resolve caller identity server-side from `STAFF_ID` / `X-Staff-Id` via `staff.staff_code`; reject missing, raw-numeric, or unknown identities with zero state change. | Must |
| `REQ-02` | Enforce role-based access control per nonprofit (Section 5). Reject extra/injected role, tenant, or `idempotency_key` arguments. | Must |
| `REQ-03` | Enforce strict nonprofit tenant isolation on all reads and writes; never leak or mutate another nonprofit's data. | Must |
| `REQ-04` | Support participant lookup (`get_participant`, `list_participants`) and fund lookup (`get_fund`, `list_funds`) scoped to the caller's nonprofit. | Must |
| `REQ-05` | Case workers create `Pending` requests for existing same-nonprofit participants and funds; creation does **not** reserve funds. | Must |
| `REQ-06` | Disallow editing requests after submission. | Must |
| `REQ-07` | Enforce exact state transitions: `Pending → Approved`, `Pending → Rejected`, `Approved → Paid`. | Must |
| `REQ-08` | Program managers approve `Pending` requests; approval atomically reserves full `amount_usd` only if `available_usd >= amount_usd`. | Must |
| `REQ-09` | Competing concurrent approvals against the same fund must not overspend (PostgreSQL `SELECT ... FOR UPDATE`). | Must |
| `REQ-10` | Program managers reject `Pending` requests; rejection leaves funding balances unchanged. | Must |
| `REQ-11` | Finance staff record simulated full-amount payments for `Approved` requests once, moving `committed` → `paid` without reducing `available` again. | Must |
| `REQ-12` | Safe retries & duplicate prevention: server-derived `idempotency_key` (`req-<sha256>`) on `create_request` blocks duplicates (`409 REQUEST_ALREADY_EXISTS`); `approve_request` is idempotent on already-`Approved`; `record_payment` is single-execution (`UNIQUE(request_id)`). | Must |
| `REQ-13` | Retrieve single requests, filtered request lists, and per-fund / nonprofit-wide funding summaries (`allocated_usd`, `committed_usd`, `paid_usd`, `available_usd`). | Must |
| `REQ-14` | Use exact positive USD (`NUMERIC(12, 2)` + `Decimal`); reject zero, negative, >2 decimal places, float, bool, or invalid strings (surface `"Amount must be greater than zero."` directly in `error.message`). | Must |
| `REQ-15` | Validate all inputs and emit canonical structured outputs/errors; leave state unchanged on failure. | Must |
| `REQ-16` | Persist all data in **PostgreSQL 16** with auto-increment integer IDs (`1, 2, 3...`), foreign keys, `CHECK` constraints, and `UNIQUE` constraints. | Must |
| `REQ-17` | Provide synthetic seed data for two nonprofits (`1` Community Bridge, `2` Harborview Family Aid). | Must |
| `REQ-18` | Provide a repeatable setup/reset CLI (`python -m scripts.seed_reset`) separate from server startup. | Must |
| `REQ-19` | Expose 12 MCP tools over `stdio` with logs sent strictly to `stderr` (`show_banner=False`). | Must |
| `REQ-20` | Automated Pytest suite covering lifecycle math, insufficient funds (incl. `$9,800` vs `$9,700`), retries, RBAC, isolation, identity, validation, concurrency, and MCP E2E. | Must |
| `REQ-21` | Reproducible LLM-free MCP client demo (`python -m scripts.demo`) executing all 11 case groups. | Must |
| `EXT-01` | Append-only `audit_events` table written inside the same transaction as every state change + `list_audit_events` / `GET /audit-events`. | Added |
| `EXT-02` | Opt-in Bearer JWT verification (`AUTH_MODE=jwt`) validating signature/exp/iss/aud and mapping `sub` to server-side `staff.staff_code` (ignoring forged token claims). | Added |
| `EXT-03` | Shared centralized error translator (`app/error_handler.py`) wired into FastAPI middleware/handlers and FastMCP middleware, surfacing clean validation error messages in `error.message`. | Added |
| `EXT-04` | Role-based Swagger UI grouping (8 `OPENAPI_TAGS` + named global auth schemes `StaffIdentityHeader` / `OAuthBearerToken`) and FastMCP tool `tags`. | Added |
| `EXT-05` | Pre-configured pgAdmin 4 browser GUI (`http://localhost:5050`, `docker/pgadmin-servers.json`) and centralized `load_dotenv` in `app/config.py`. | Added |

---

## 3. Business Behavior

### State Machine

```mermaid
stateDiagram-v2
    [*] --> Pending : create_request (case_worker)
    Pending --> Approved : approve_request (program_manager)
    Approved --> Approved : approve_request (Idempotent replay — no side effect)
    Pending --> Rejected : reject_request (program_manager)
    Approved --> Paid : record_payment (finance_staff)
    Rejected --> [*]
    Paid --> [*]
```

| From | Action | Role | Precondition | To | Financial Effect |
| :--- | :--- | :--- | :--- | :--- | :--- |
| *(none)* | `create_request` | `case_worker` | Participant & fund in same nonprofit; `amount_usd > 0`; unique auto-derived `idempotency_key` | `Pending` | None |
| `Pending` | `approve_request` | `program_manager` | Same nonprofit; `available_usd >= amount_usd` | `Approved` | `committed += amount_usd`, `available -= amount_usd` |
| `Approved` | `approve_request` | `program_manager` | Same nonprofit (idempotent retry) | `Approved` | None (no duplicate audit row) |
| `Pending` | `reject_request` | `program_manager` | Same nonprofit | `Rejected` | None |
| `Approved` | `record_payment` | `finance_staff` | Same nonprofit; no existing payment row | `Paid` | `committed -= amount_usd`, `paid += amount_usd` (`available` unchanged) |

### Budget Calculations & Invariants
Balances are **derived directly from persisted rows** using exact `Decimal` USD:
- `allocated_usd` = `funds.allocated_usd`
- `committed_usd` = `SUM(amount_usd)` of `assistance_requests` with `status = 'Approved'`
- `paid_usd` = `SUM(amount_usd)` of rows in `payments`
- `available_usd` = `allocated_usd - committed_usd - paid_usd`

**Invariant:** `allocated_usd == committed_usd + paid_usd + available_usd` and `available_usd >= Decimal("0.00")`.

**Worked example:** Fund `1` allocated `$10,000.00`:
1. Create `$300.00` → `Pending`: committed `$0.00`, paid `$0.00`, available `$10,000.00`.
2. Approve → `Approved`: committed `$300.00`, paid `$0.00`, available `$9,700.00`.
3. Pay → `Paid`: committed `$0.00`, paid `$300.00`, available `$9,700.00`.
4. Create `$9,800.00` → `Pending` (allowed; no reservation yet); Approve → `409 INSUFFICIENT_FUNDS` (`"Fund 'Housing Stability Grant' has $9,700.00 available; request requires $9,800.00."`), stays `Pending`, available remains `$9,700.00`.

### Validation, Automatic Idempotency & Concurrency Behavior
- **Amounts:** External string `amount_usd` parsed via `parse_usd_amount` to quantized `Decimal("0.01")` (`0 < amount <= $1,000,000.00`, max 2 decimal places). Floats, bools, >2 decimals, zero, and negatives raise `VALIDATION_ERROR` (`"Amount must be greater than zero."` for `<= 0`).
- **Automatic Idempotency Key:** `build_request_idempotency_key(...)` computes `req-<sha256[:32]>` from `(nonprofit_id, participant_id, fund_id, category, normalized purpose, amount_usd)`. `idempotency_key` is **not** accepted in Swagger/API/MCP request inputs (`422 VALIDATION_ERROR` if sent). Duplicate submissions (including concurrent races) return `409 REQUEST_ALREADY_EXISTS` (`"Request already exists."`, `details.existing_request_id`).
- **Retries:** `approve_request` on `Approved` is idempotent; `reject_request` on non-`Pending` returns `INVALID_STATE_TRANSITION`; `record_payment` on `Paid` returns `PAYMENT_ALREADY_RECORDED` (`409`, backed by `UNIQUE(request_id)`).
- **Concurrency Safety (PostgreSQL 16):** Critical writes execute inside `begin_transaction(db_session)` paired with **`SELECT ... FOR UPDATE`** row locks on `funds` and `assistance_requests`.

---

## 4. Data Model (PostgreSQL 16, Integer Auto-Increment PKs, `NUMERIC(12, 2)` USD)

All entities live in separate files under `app/models/`. Every PK and FK is an `INTEGER` (`autoincrement=True`).

```mermaid
erDiagram
    NONPROFITS ||--o{ STAFF : employs
    NONPROFITS ||--o{ PARTICIPANTS : serves
    NONPROFITS ||--o{ FUNDS : owns
    NONPROFITS ||--o{ ASSISTANCE_REQUESTS : scopes
    PARTICIPANTS ||--o{ ASSISTANCE_REQUESTS : receives
    FUNDS ||--o{ ASSISTANCE_REQUESTS : funds
    ASSISTANCE_REQUESTS ||--o| PAYMENTS : paid_by
    NONPROFITS ||--o{ AUDIT_EVENTS : logs
```

| Table | Key Columns & Constraints |
| :--- | :--- |
| `nonprofits` | `id` PK (`int`), `name` NOT NULL, `created_at` |
| `staff` | `id` PK (`int`), `staff_code` UNIQUE indexed (`<role>_<nonprofit_id>`), `nonprofit_id` FK→`nonprofits`, `name`, `email` UNIQUE, `role` CHECK, `created_at` |
| `participants` | `id` PK (`int`), `nonprofit_id` FK→`nonprofits`, `full_name`, `external_ref`, UNIQUE(`nonprofit_id`, `external_ref`), `created_at` |
| `funds` | `id` PK (`int`), `nonprofit_id` FK→`nonprofits`, `name`, `allocated_usd` `NUMERIC(12, 2)` CHECK(`> 0`), `created_at` |
| `assistance_requests` | `id` PK (`int`), `nonprofit_id` FK, `participant_id` FK, `fund_id` FK, `idempotency_key` NOT NULL, UNIQUE(`nonprofit_id`, `idempotency_key`), `category` CHECK, `purpose`, `amount_usd` `NUMERIC(12, 2)` CHECK(`> 0`), `status` CHECK, `created_by_staff_id` FK, `created_at`, `decided_by_staff_id` FK NULL, `decided_at` NULL, `rejection_reason` NULL |
| `payments` | `id` PK (`int`), `nonprofit_id` FK, `request_id` FK **UNIQUE**, `fund_id` FK, `amount_usd` `NUMERIC(12, 2)` CHECK(`> 0`), `recorded_by_staff_id` FK, `reference_code`, `paid_at` |
| `audit_events` | `id` PK (`int`), `nonprofit_id` FK, `actor_staff_id` FK, `actor_role`, `action` CHECK, `entity_type`, `entity_id` (`int`), `request_id` (`int` NULL), `details_json`, `created_at` |

---

## 5. Permissions & Identity

- **`AUTH_MODE=fixture` (default):** Exact DB lookup of `STAFF_ID` (MCP) / `X-Staff-Id` (HTTP) against `staff.staff_code`. Missing → `IDENTITY_MISSING` (`401`); unknown or raw integer (`"1"`) → `IDENTITY_UNKNOWN` (`401`).
- **`AUTH_MODE=jwt` (opt-in HTTP mode):** `app/auth/jwt_auth.py` validates Bearer JWT (signature, `exp`, `sub`, optional `iss`/`aud`), then looks up `sub` against `staff.staff_code`. Forged role/nonprofit token claims are ignored.
- Extra keys passed to tools or HTTP endpoints (e.g., `role`, `idempotency_key`) are rejected with `VALIDATION_ERROR` (`422`).

| Tool / Action | `case_worker` | `program_manager` | `finance_staff` |
| :--- | :---: | :---: | :---: |
| `create_request` | Allow | Deny | Deny |
| `approve_request` / `reject_request` | Deny | Allow | Deny |
| `record_payment` | Deny | Deny | Allow |
| 8 Query tools + HTTP `GET /whoami` | Allow | Allow | Allow |

---

## 6. MCP Interface (`fastmcp==4.2.12`, 12 Tools)

Zero direct DB imports exist in `app/mcp/`; every tool runs via `app/services/runner.py:execute_as_staff(...)`.

### Canonical Error Envelope (`app/error_handler.py`)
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
**Error codes:** `IDENTITY_MISSING` (401), `IDENTITY_UNKNOWN` (401), `INVALID_TOKEN` (401), `FORBIDDEN_ROLE` (403), `NOT_FOUND` (404), `METHOD_NOT_ALLOWED` (405), `INVALID_STATE_TRANSITION` (409), `INSUFFICIENT_FUNDS` (409), `PAYMENT_ALREADY_RECORDED` (409), `REQUEST_ALREADY_EXISTS` (409), `IDEMPOTENCY_KEY_CONFLICT` (409, reserved), `VALIDATION_ERROR` (422), `AUTH_CONFIG_ERROR` (500), `INTERNAL_ERROR` (500).

### Tool Catalog (12 Tools)

| Tool Name | Tags | Input Parameters | Output Shape |
| :--- | :--- | :--- | :--- |
| `create_request` | `case_worker`, `requests`, `write` | `participant_id: int, fund_id: int, category, purpose, amount_usd: str` | `{ request }` |
| `approve_request` | `program_manager`, `requests`, `write` | `request_id: int` | `{ request, fund_summary }` |
| `reject_request` | `program_manager`, `requests`, `write` | `request_id: int, reason?` | `{ request }` |
| `record_payment` | `finance_staff`, `payments`, `write` | `request_id: int, reference_code?` | `{ request, payment, fund_summary }` |
| `get_request` | `all_staff`, `requests`, `read` | `request_id: int` | `{ request, payment \| null }` |
| `list_requests` | `all_staff`, `requests`, `read` | `status?, fund_id?: int, participant_id?: int` | `{ requests }` |
| `get_participant` | `all_staff`, `participants`, `read` | `participant_id: int` | `{ participant }` |
| `list_participants` | `all_staff`, `participants`, `read` | `query?` | `{ participants }` |
| `get_fund` | `all_staff`, `funds`, `read` | `fund_id: int` | `{ fund }` |
| `list_funds` | `all_staff`, `funds`, `read` | *(none)* | `{ funds }` |
| `get_fund_summary` | `all_staff`, `funds`, `read` | `fund_id?: int` | `{ nonprofit_id, totals, funds }` |
| `list_audit_events` | `all_staff`, `audit`, `read` | `request_id?: int, action?, limit?` | `{ audit_events }` |

---

## 7. Synthetic Seed Data (`python -m scripts.seed_reset`)

- **Nonprofit `1` — Community Bridge:**
  - Staff: `1` / `case_worker_1`, `2` / `program_manager_1`, `3` / `finance_staff_1`
  - Participants: `1` Elena Morales, `2` Marcus Wright, `3` Devon Brooks
  - Funds: `1` Housing Stability (`$10,000.00`), `2` Transit & Utilities (`$2,500.00`)
- **Nonprofit `2` — Harborview Family Aid:**
  - Staff: `4` / `case_worker_2`, `5` / `program_manager_2`, `6` / `finance_staff_2`
  - Participants: `4` Noah Bennett, `5` Aisha Omar
  - Fund: `3` Family Emergency Fund (`$5,000.00`)
  - Request: `1` (`$400.00`, `Approved`, auto-derived `idempotency_key`) for immediate cross-tenant isolation testing

---

## 8. Acceptance Criteria (Verified)

1. **Full lifecycle math:** On Fund `1` (`$10,000.00`), create `"300.00"` → `Pending` (`$10,000.00` available); approve → `Approved` (`$300.00` committed, `$9,700.00` available); pay → `Paid` (`$0.00` committed, `$300.00` paid, `$9,700.00` available).
2. **Rejection:** Rejecting a `Pending` request leaves balances unchanged.
3. **Insufficient funds:** Approving `$3,000.00` on Fund `2` (`$2,500.00`) or `$9,800.00` on Fund `1` (`$9,700.00` remaining) → `409 INSUFFICIENT_FUNDS`, stays `Pending`, zero approval audit event.
4. **Concurrent approvals:** Two simultaneous `$2,000.00` approvals on Fund `2` (`$2,500.00`) yield `["approved", "insufficient_funds"]`, `$500.00` available.
5. **Auto idempotency & retries:**
   - Submitting identical `create_request` payload twice (incl. casing/spacing variants or concurrent threads) → `409 REQUEST_ALREADY_EXISTS` with `existing_request_id` (1 DB row, 1 audit row).
   - Passing `idempotency_key` in API/MCP input → `422 VALIDATION_ERROR`.
   - Re-approving an `Approved` request → idempotent success (1 audit row).
   - Re-paying a `Paid` request → `409 PAYMENT_ALREADY_RECORDED` (1 `payments` row).
6. **RBAC & isolation:** Wrong role → `403 FORBIDDEN_ROLE`; cross-nonprofit read/write/link → `404 NOT_FOUND`; cross-tenant `list_audit_events` → `[]`.
7. **Auth & validation:** Missing/unknown/raw-numeric identity → `401`; `"0.00"` / `"-10.00"` → `422` with `error.message == "Amount must be greater than zero."`.
8. **JWT mode:** Valid token resolves `staff.staff_code` while ignoring forged claims; invalid/expired tokens → `401 INVALID_TOKEN`.
9. **Centralized errors & OpenAPI:** `404`/`405`/`500` canonical JSON; OpenAPI exposes `StaffIdentityHeader`, `OAuthBearerToken`, 8 role-based tags, and no `idempotency_key` in `CreateRequestExternalInput`.

---

## 9. Production Security Design

For a remote HTTP-hosted MCP server in production (Streamable HTTP behind TLS):
1. **OAuth 2.1 / OIDC Resource Server:** Publish Protected Resource Metadata (RFC 9728) referencing the existing Authorization Server.
2. **Token Validation:** Require `Authorization: Bearer <JWT>`; verify signature via cached JWKS, `iss`, `aud`, `exp`/`nbf`, and scopes.
3. **Caller Mapping:** Map verified `sub` server-side against the nonprofit membership table. Never trust raw body arguments for `role` or `nonprofit_id`.
4. **Defense in Depth:** Rate limiting, immutable append-only `audit_events`, short-lived tokens, safe masked error responses, and tenant-scoped queries everywhere.

---

## 10. Revision Log

| Version | Date | Summary | Reason |
| :--- | :--- | :--- | :--- |
| `1.0` | 2026-12-30 | Initial pre-implementation specification created. | Baseline deliverable prior to coding. |
| `1.1`–`1.5` | 2026-12-30 | Layered architecture, tool naming, append-only `audit_events`, centralized `error_handler.py`, opt-in JWT, split models/services. | Iterative alignment & gap fixes. |
| `2.0` | 2026-12-30 | Switched storage exclusively to **PostgreSQL 16** (`SELECT ... FOR UPDATE`, removed SQLite). | Explicitly requested by user. |
| `2.1` | 2026-12-30 | Switched MCP server to third-party **`fastmcp==4.2.12`**. | Explicitly requested by user. |
| `2.2` | 2026-12-30 | Removed extra `whoami` MCP tool (12 MCP tools; kept HTTP `GET /whoami`). | Trim unnecessary MCP tool. |
| `2.3` | 2026-12-30 | Added Swagger global auth schemes, 8 role-based `OPENAPI_TAGS`, FastMCP tool `tags`, pgAdmin 4 GUI, centralized `load_dotenv` in `app/config.py`. | Improved DX, inspection, and env consistency. |
| `2.4` | 2026-12-30 | Converted all 7 tables to **auto-increment integer IDs** (`1, 2, 3...`), converted all currency to exact **USD `NUMERIC(12, 2)` / `Decimal`** (removed all `*_cents`), surfaced specific validation error messages directly in `error.message` (`"Amount must be greater than zero."`). | Requested DB & validation improvements. |
| `2.5` | 2026-12-30 | Added unique `staff.staff_code` (`<role>_<nonprofit_id>`) for `STAFF_ID` / `X-Staff-Id` / JWT `sub`; removed `idempotency_key` from all request inputs and derived it automatically server-side (`req-<sha256>`, `409 REQUEST_ALREADY_EXISTS`); added `$9,800` vs `$9,700` case and expanded `scripts/demo.py` to 11 case groups (`45/45` pytest + full demo passing). | Requested UX, header readability, and automatic duplicate protection. |

---

## 11. Known Limitations, Deferred Work & Submission Index

- **Known limitations & deferred priorities** (no Alembic migrations, fixture-only `stdio` auth, single currency/fund per request, no pagination/rate limiting, uncommitted initial git history, committed-only `audit_events`): see [docs/AI_WORKFLOW.md](docs/AI_WORKFLOW.md).
- **Actual time spent & AI-assisted workflow examples (3 examples + scope transparency note on `EXT-01`–`EXT-05`):** see [docs/AI_WORKFLOW.md](docs/AI_WORKFLOW.md).
- **Requirement-to-implementation-to-test traceability:** see [docs/TRACEABILITY.md](docs/TRACEABILITY.md).
- **Setup, run, test, demo & troubleshooting guide:** see [README.md](README.md).
- **Structured spec artifacts (`.hash/`):** [requirements.md](.hash/specs/community-bridge-funding/requirements.md), [design.md](.hash/specs/community-bridge-funding/design.md), [tasks.md](.hash/specs/community-bridge-funding/tasks.md).
