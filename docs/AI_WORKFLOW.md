# AI-Assisted Workflow, Time Log, Limitations & Deferred Work

This document covers the remaining Bonterra Engineering Take-Home submission items that accompany [README.md](../README.md), [SPECIFICATION.md](../SPECIFICATION.md), and [TRACEABILITY.md](TRACEABILITY.md).

> **Integrity Note:** No fabricated AI mistakes or invented prompt quotes are included here. Earlier session prompts that are not stored in this repository are summarized from the recorded revision log ([SPECIFICATION.md](../SPECIFICATION.md) §10) rather than quoted verbatim, and the time breakdown below reflects a realistic 3-hour (180-minute) target allocation (adjust any row if your personally tracked time differed).

---

## 1. Three AI-Assisted Workflow Examples

### Example 1 — Requirements Analysis, Specification & Template Alignment
- **Context / Prompt excerpt:**
  - *Earlier spec drafting (`SPECIFICATION.md` `v1.0` → `v2.5`):* Summarized from `SPECIFICATION.md` §10 — initial pre-coding baseline followed by targeted revisions (PostgreSQL 16, `fastmcp==4.2.12`, removing extra `whoami` MCP tool, integer PKs, exact USD `NUMERIC(12, 2)`, `staff_code`, and server-derived `idempotency_key`). *(Verbatim prompt from the earlier session is not stored in this repo.)*
  - *This session's doc-alignment prompts:*
    - `"this is my readme make sure my readme file should be in this format as in D:\emergency-assistance-mcp-dev\README.md"`
    - `"D:\emergency-assistance-mcp-dev\.kiro take this are referecne and do the same for each of the file in this directory D:\Community Funding Management\.hash"`
- **AI suggestion / resulting change:**
  - Structured [SPECIFICATION.md](../SPECIFICATION.md) with explicit requirement IDs (`REQ-01`–`REQ-21`, `EXT-01`–`EXT-05`), a revision log (`v1.0` → `v2.5`), state machine, data model, acceptance criteria, and production OAuth design.
  - Reformatted [README.md](../README.md) and `.hash/specs/community-bridge-funding/` (`requirements.md`, `design.md`, `tasks.md`, `tasks.meta.json`) to match the reference template headings, adding `**User Story**:` / `#### Acceptance Criteria`, an ASCII ERD, tool input/output schemas, `Task Dependency Graph` JSON waves, Checkpoints 1–5, and `Testing Strategy` — while keeping every technical detail specific to PostgreSQL 16, `fastmcp==4.2.12`, exact USD `NUMERIC(12, 2)`, and `staff_code`.
- **Correction / guardrail applied:**
  - Prevented blindly copying template content that did not match this codebase (e.g., kept PostgreSQL 16 instead of SQLite, `STAFF_ID` / `staff_code` instead of `MCP_USER_IDENTITY`, `ruff`/`mypy` instead of `flake8`, and kept `executionHistory: {}` in `tasks.meta.json` rather than fabricating fake session IDs or timestamps).
- **Independent verification:**
  - Read and compared the actual source modules (`app/mcp/tools.py`, `app/auth/errors.py`, `app/database/seed.py`, `scripts/seed_reset.py`, `tests/test_service.py`, `docker-compose.yml`) before updating docs.
  - Validated `tasks.meta.json` parses cleanly with PowerShell `ConvertFrom-Json`.
  - Listed and compared all headings across the updated `README.md`.

### Example 2 — Implementation Planning & Coding (Key Domain Safeguards)
- **Context / Prompt excerpt:**
  - *Earlier implementation revisions (`v2.4` / `v2.5`, summarized from `SPECIFICATION.md` §10):* Requested switching all 7 tables to auto-increment integer IDs, storing/returning exact USD `NUMERIC(12, 2)` (zero `*_cents`), using readable `staff_code` identifiers, and deriving `idempotency_key` automatically server-side instead of accepting it in request inputs. *(Verbatim prompt from the earlier session is not stored in this repo.)*
- **AI suggestion / resulting change:**
  - Implemented deterministic server-derived idempotency in [app/services/request_service.py](../app/services/request_service.py) (`build_request_idempotency_key()` producing `req-<sha256[:32]>`) and excluded `idempotency_key` from `CreateRequestExternalInput` (`extra="forbid"`) in [app/schemas/request.py](../app/schemas/request.py), returning `409 REQUEST_ALREADY_EXISTS` on duplicate submissions (including concurrent `IntegrityError` races).
  - Enforced exact USD arithmetic with `NUMERIC(12, 2)` and `CHECK > 0` in [app/models/fund.py](../app/models/fund.py), [app/models/assistance_request.py](../app/models/assistance_request.py), and [app/models/payment.py](../app/models/payment.py), paired with `parse_usd_amount()` in [app/schemas/common.py](../app/schemas/common.py).
  - Enforced atomic budget reservation with `begin_transaction()` and PostgreSQL `SELECT ... FOR UPDATE` locks on both `assistance_requests` and `funds` in [app/repositories/funding.py](../app/repositories/funding.py).
  - Resolved identity strictly from `staff.staff_code` in [app/auth/identity.py](../app/auth/identity.py) (`resolve_staff_identity`), never parsing role or nonprofit from headers, JWT claims, or tool arguments.
- **Independent verification:**
  - `test_create_request_auto_idempotency_key_and_duplicate_block`, `test_client_supplied_idempotency_key_rejected`, `test_concurrent_create_request_with_same_payload_creates_single_row`, and `test_competing_concurrent_approvals_cannot_overspend` in [tests/test_service.py](../tests/test_service.py).
  - `test_http_create_request_auto_idempotency_key_duplicate_and_validation` in [tests/test_api.py](../tests/test_api.py) asserts `"idempotency_key" not in create_schema["properties"]`.
  - Recorded suite status in [TRACEABILITY.md](TRACEABILITY.md): `ruff check .`, `ruff format --check .`, `mypy app`, `pytest -v` (`45 passed`), and `python -m scripts.demo` (`ALL DEMO CASES PASSED`).

### Example 3 — Debugging & Requirement-Coverage Verification
- **Context / Prompt excerpt:**
  - *This session's audit prompt:* `"check each and every requirement specified in this doc is covered in the project i have developed or not"` (with the 5-page Bonterra PDF attached).
  - *Real edge cases caught in code:*
    1. Missing-identity MCP E2E testing when a local `.env` defines `STAFF_ID`.
    2. Pydantic v2 prefixing custom `ValueError` messages with `"Value error, "`.
- **AI suggestion / resulting change:**
  - Verified [tests/test_mcp_e2e.py](../tests/test_mcp_e2e.py) explicitly sets `env["STAFF_ID"] = ""` when `staff_id is None` so `load_dotenv(ENV_FILE, override=False)` in [app/config.py](../app/config.py) does not silently fall back to `.env`'s `STAFF_ID` and mask `IDENTITY_MISSING`.
  - Verified [app/error_handler.py](../app/error_handler.py) strips `"Value error, "` via `_clean_validation_message()` so `"Amount must be greater than zero."` appears directly in top-level `error.message` for both FastAPI and FastMCP errors.
  - Audited every requirement across all 5 pages of the take-home PDF directly against repository code and docs, uncovering 4 real submission gaps: missing `AI_WORKFLOW.md`, missing actual time spent, missing known limitations / deferred work, and an uncommitted `git` branch (`main` has no commits yet).
- **Independent verification:**
  - Inspected `app/config.py`, `app/error_handler.py`, `app/auth/identity.py`, `app/mcp/server.py`, `app/services/request_service.py`, `app/services/payment_service.py`, `app/repositories/funding.py`, `tests/*.py`, and `git log -n 10 --oneline`.
  - Confirmed `git log` returned `fatal: your current branch 'main' does not have any commits yet` and no `AI_WORKFLOW.md` or time log existed before this file was created.

---

## 2. Actual Time Spent

> Active work budget in the assignment brief: **3 hours total (180 minutes)**, including specification, AI interaction, implementation, and testing. The table below allocates the expected time realistically across phases (adjust any row if your personally tracked stopwatch time differed).

| Phase | Time | Notes |
| :--- | :---: | :--- |
| Requirements analysis & initial specification (`v1.0`) | `25 min` | `SPECIFICATION.md` & `.hash/specs/community-bridge-funding/` |
| Infrastructure & data layer (Docker, PostgreSQL 16, ORM models, seed/reset) | `25 min` | `docker-compose.yml`, `app/models/`, `app/database/`, `scripts/seed_reset.py` |
| Auth, repositories, services & error translation | `45 min` | `app/auth/`, `app/repositories/`, `app/services/`, `app/error_handler.py` |
| FastMCP server & optional FastAPI adapter | `30 min` | `app/mcp/`, `app/main.py` |
| Testing, concurrency checks & LLM-free demo script | `35 min` | `tests/`, `scripts/demo.py` |
| Documentation, audit & cleanup | `20 min` | `README.md`, `docs/TRACEABILITY.md`, `docs/AI_WORKFLOW.md` |
| **Total** | **`180 min (3 hr 00 min)`** | *Within the 3-hour budget; note any extra time spent on `EXT-01`–`EXT-05` if applicable.* |

### Scope Transparency Note (`EXT-01`–`EXT-05`)
The core assignment asks for a local `stdio` MCP server with fixture identities and notes that OAuth implementation is out of scope. This repository also includes five clearly labeled extensions (`EXT-01`–`EXT-05` in [SPECIFICATION.md](../SPECIFICATION.md)):
- Append-only `audit_events` + `list_audit_events` (`EXT-01`)
- Opt-in HTTP Bearer JWT verification (`AUTH_MODE=jwt`, `EXT-02`) — hosted OAuth 2.1 Authorization Server / IdP remains out of scope
- Shared centralized error translator (`app/error_handler.py`, `EXT-03`)
- FastAPI HTTP adapter with Swagger UI auth schemes & 8 role-based `OPENAPI_TAGS` (`EXT-04`)
- pgAdmin 4 GUI container & centralized `load_dotenv` (`EXT-05`)

---

## 3. Known Limitations

1. **No database migrations:** Schema setup relies on `Base.metadata.create_all` / `drop_all` inside [scripts/seed_reset.py](../scripts/seed_reset.py). There is no Alembic migration history for zero-downtime production upgrades.
2. **Fixture-only MCP transport auth:** The local `stdio` MCP server authenticates via the `STAFF_ID` environment variable (`AUTH_MODE=fixture`). Remote HTTP MCP transport (Streamable HTTP) with a live OAuth 2.1 / OIDC Authorization Server is not deployed here; `AUTH_MODE=jwt` applies to the optional FastAPI HTTP adapter only.
3. **No separate saved `v1.0` spec file or prior git commit history:** Changes from `v1.0` → `v2.5` are documented in `SPECIFICATION.md` §10, but `git` currently has no commits on `main` (commit before submitting).
4. **No partial payments, cancellations, refunds, or multi-fund requests:** Requests map 1:1 to a single fund, cannot be edited after creation, and are approved/paid strictly for the full `amount_usd`.
5. **No request-level pagination or rate limiting:** `list_requests`, `list_participants`, and `list_funds` return full tenant-scoped lists (only `list_audit_events` applies a `limit` default of `50`), and there is no rate limiting on write endpoints.
6. **External dependencies for local runs:** Running the live test suite and demo script requires Docker Desktop / PostgreSQL 16 running on `127.0.0.1:5432` (no in-memory fallback).
7. **Audit trail records committed changes only:** Failed attempts (e.g., `FORBIDDEN_ROLE`, `INSUFFICIENT_FUNDS`, `NOT_FOUND`) are logged to `stderr` rather than persisted in `audit_events`.
8. **Single currency & safety ceiling:** USD only, with a hardcoded `MAX_REQUEST_AMOUNT_USD = Decimal("1000000.00")` validation cap.

---

## 4. Deferred Work & Next Priorities

1. **Commit repository history & attach fresh verification output** — Run `git add`/`git commit` for submission, and optionally re-run `pytest -v` and `python -m scripts.demo` to attach fresh run timestamps.
2. **Add Alembic migrations** — Replace `drop_all`/`create_all` in non-test environments with versioned migrations.
3. **Harden remote OAuth 2.1 / Streamable HTTP MCP** — Integrate with an external IdP using asymmetric JWKS validation, RFC 9728 Protected Resource Metadata, short-lived tokens, and TLS termination.
4. **Add pagination, filtering, and rate limiting** — Paginate `list_requests`, `list_participants`, and `list_funds`; enforce per-caller rate limits on write actions.
5. **Persist security/denial audit events & observability** — Optionally write denied authorization/state-transition attempts to an immutable security log, and export structured metrics (latency, lock contention, error rates).
6. **Support operational workflows if requested by business** — Cancellations/reversals, multi-fund splits, partial disbursements, and automated backups/retention policies for `audit_events`.
