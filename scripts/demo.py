"""Reproducible, LLM-free MCP client demonstration covering ALL business & security cases.

Spawns the real stdio MCP server subprocess using each unique ``staff_code``
(``<role>_<nonprofit_id>``) and verifies every case in order:
  0. Seed Reset (clean integer IDs 1..N, exact USD NUMERIC(12, 2) balances).
  1. Tool discovery (all 12 tools; no ``whoami`` MCP tool).
  2. Missing, unknown, and raw-numeric identity rejection.
  3. Input validation (zero amount, >2 decimals, injected ``role``).
  4. Request creation + automatic content-based idempotency (no key in input).
  5. Role-based access control (RBAC) across all 3 roles.
  6. Cross-nonprofit isolation (participants, funds, requests, same payload in other tenant).
  7. Approval (atomic reservation, idempotent re-approve, invalid transitions).
  8. Payment (single execution, duplicate blocked, paid-state lock).
  9. Rejection leaves funding balances unchanged.
 10. Insufficient funds ($9,800.00 request vs $9,700.00 available on Fund 1).
 11. Final funding summary & append-only tenant-isolated audit trail.

Usage:
    python -m scripts.demo
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from sqlalchemy.engine import make_url

from app.config import PROJECT_ROOT, get_settings
from app.database.seed import seed_database
from app.database.session import create_db_engine


def print_demo_step(step_title: str, step_output: Any) -> None:
    print(f"\n=== {step_title} ===")
    print(json.dumps(step_output, indent=2))


def build_server_parameters(staff_code: str, database_url: str) -> StdioServerParameters:
    server_env = dict(os.environ)
    server_env["DATABASE_URL"] = database_url
    server_env["STAFF_ID"] = staff_code
    server_env["PYTHONUNBUFFERED"] = "1"
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp.server"],
        env=server_env,
        cwd=str(PROJECT_ROOT),
    )


@asynccontextmanager
async def open_mcp_session(staff_code: str, database_url: str) -> AsyncIterator[ClientSession]:
    server_parameters = build_server_parameters(staff_code, database_url)
    async with stdio_client(server_parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as client_session:
            await client_session.initialize()
            yield client_session


async def call_tool(
    session: ClientSession,
    tool_name: str,
    tool_arguments: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any]]:
    tool_result = await session.call_tool(tool_name, tool_arguments or {})
    response_payload = dict(tool_result.structured_content or {})
    return bool(tool_result.is_error), response_payload


async def run_demo() -> None:
    settings = get_settings()
    database_url = settings.database_url
    safe_url = make_url(database_url).render_as_string(hide_password=True)

    # 0. Start from a clean, deterministic seeded state.
    engine = create_db_engine(database_url)
    seeded_counts = seed_database(engine, reset=True)
    engine.dispose()
    print_demo_step(
        "0. Seed Reset Complete",
        {"database": safe_url, "seeded": seeded_counts},
    )

    # 2. Missing, unknown/forged, and raw-integer identities are rejected.
    async with open_mcp_session("", database_url) as missing_session:
        has_error, res = await call_tool(missing_session, "list_funds")
        assert has_error and res["error"]["code"] == "IDENTITY_MISSING", res
        print_demo_step("2a. Missing Identity Blocked (STAFF_ID='')", res)

    async with open_mcp_session("program_manager_999", database_url) as unknown_session:
        has_error, res = await call_tool(unknown_session, "list_funds")
        assert has_error and res["error"]["code"] == "IDENTITY_UNKNOWN", res
        print_demo_step("2b. Unknown Staff Code Blocked (program_manager_999)", res)

    async with open_mcp_session("1", database_url) as raw_int_session:
        has_error, res = await call_tool(raw_int_session, "list_funds")
        assert has_error and res["error"]["code"] == "IDENTITY_UNKNOWN", res
        print_demo_step("2c. Raw Integer Header Blocked (STAFF_ID='1')", res)

    # Open one persistent MCP stdio session per valid staff_code for speed & clarity.
    async with (
        open_mcp_session("case_worker_1", database_url) as cb_case,
        open_mcp_session("program_manager_1", database_url) as cb_mgr,
        open_mcp_session("finance_staff_1", database_url) as cb_fin,
        open_mcp_session("case_worker_2", database_url) as hfa_case,
        open_mcp_session("program_manager_2", database_url) as hfa_mgr,
    ):
        # 1. Tool discovery (all 12 tools; no whoami).
        tools_response = await cb_case.list_tools()
        discovered_tools = sorted(tool.name for tool in tools_response.tools)
        assert len(discovered_tools) == 12, discovered_tools
        print_demo_step("1. Discovered 12 MCP Tools (case_worker_1)", discovered_tools)

        # 3. Input validation & privilege escalation rejection.
        has_error, res = await call_tool(
            cb_case,
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Zero amount check",
                "amount_usd": "0.00",
            },
        )
        assert has_error and res["error"]["message"] == "Amount must be greater than zero.", res
        print_demo_step("3a. Zero Amount Validation Error", res)

        has_error, res = await call_tool(
            cb_case,
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Too precise amount",
                "amount_usd": "12.345",
            },
        )
        assert has_error and res["error"]["code"] == "VALIDATION_ERROR", res
        print_demo_step("3b. More Than 2 Decimals Rejected", res)

        has_error, res = await call_tool(
            cb_case,
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Role spoof attempt",
                "amount_usd": "50.00",
                "role": "program_manager",
            },
        )
        assert has_error and res["error"]["code"] == "VALIDATION_ERROR", res
        print_demo_step("3c. Injected 'role' Argument Rejected", res)

        # 4. Create Request 2 ($300.00) + automatic content-based idempotency.
        create_rent_payload = {
            "participant_id": 1,
            "fund_id": 1,
            "category": "rent",
            "purpose": "Emergency rent assistance (demo)",
            "amount_usd": "300.00",
        }
        has_error, created_res = await call_tool(cb_case, "create_request", create_rent_payload)
        assert not has_error, created_res
        req_2_id = created_res["request"]["id"]
        print_demo_step("4a. Request Created (Pending, no reservation yet)", created_res)

        has_error, summary_before = await call_tool(cb_case, "get_fund_summary", {"fund_id": 1})
        assert not has_error and summary_before["totals"]["available_usd"] == "$10,000.00"
        print_demo_step("4b. Fund 1 Still $10,000.00 Available", summary_before)

        has_error, dup_res = await call_tool(
            cb_case,
            "create_request",
            {**create_rent_payload, "purpose": "  emergency   rent assistance (demo) "},
        )
        assert has_error and dup_res["error"]["code"] == "REQUEST_ALREADY_EXISTS", dup_res
        assert dup_res["error"]["details"]["existing_request_id"] == req_2_id
        print_demo_step("4c. Duplicate Payload Blocked (REQUEST_ALREADY_EXISTS)", dup_res)

        has_error, injected_key = await call_tool(
            cb_case,
            "create_request",
            {
                "participant_id": 2,
                "fund_id": 2,
                "category": "transportation",
                "purpose": "Monthly transit pass",
                "amount_usd": "150.00",
                "idempotency_key": "client-supplied-key",
            },
        )
        assert has_error and injected_key["error"]["code"] == "VALIDATION_ERROR", injected_key
        print_demo_step("4d. Client-Supplied idempotency_key Rejected", injected_key)

        has_error, req_3_res = await call_tool(
            cb_case,
            "create_request",
            {
                "participant_id": 2,
                "fund_id": 2,
                "category": "transportation",
                "purpose": "Monthly transit pass",
                "amount_usd": "150.00",
            },
        )
        assert not has_error, req_3_res
        req_3_id = req_3_res["request"]["id"]
        print_demo_step("4e. Request 3 Created (auto-derived idempotency_key)", req_3_res)

        # 5. Role-based access control (RBAC).
        has_error, rbac_1 = await call_tool(cb_case, "approve_request", {"request_id": req_2_id})
        assert has_error and rbac_1["error"]["code"] == "FORBIDDEN_ROLE"
        print_demo_step("5a. Case Worker Cannot Approve", rbac_1)

        has_error, rbac_2 = await call_tool(cb_case, "record_payment", {"request_id": req_2_id})
        assert has_error and rbac_2["error"]["code"] == "FORBIDDEN_ROLE"
        print_demo_step("5b. Case Worker Cannot Record Payment", rbac_2)

        has_error, rbac_3 = await call_tool(
            cb_mgr,
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Manager create attempt",
                "amount_usd": "50.00",
            },
        )
        assert has_error and rbac_3["error"]["code"] == "FORBIDDEN_ROLE"
        print_demo_step("5c. Program Manager Cannot Create Request", rbac_3)

        has_error, rbac_4 = await call_tool(cb_fin, "approve_request", {"request_id": req_2_id})
        assert has_error and rbac_4["error"]["code"] == "FORBIDDEN_ROLE"
        print_demo_step("5d. Finance Staff Cannot Approve Request", rbac_4)

        # 6. Cross-nonprofit isolation.
        has_error, cross_part = await call_tool(cb_case, "get_participant", {"participant_id": 4})
        assert has_error and cross_part["error"]["code"] == "NOT_FOUND"
        print_demo_step("6a. Cross-Tenant Participant Lookup Blocked", cross_part)

        has_error, cross_fund = await call_tool(cb_case, "get_fund", {"fund_id": 3})
        assert has_error and cross_fund["error"]["code"] == "NOT_FOUND"
        print_demo_step("6b. Cross-Tenant Fund Lookup Blocked", cross_fund)

        has_error, cross_req = await call_tool(cb_mgr, "get_request", {"request_id": 1})
        assert has_error and cross_req["error"]["code"] == "NOT_FOUND"
        print_demo_step("6c. Cross-Tenant Request Lookup Blocked (Seeded ID 1)", cross_req)

        has_error, hfa_same_payload = await call_tool(
            hfa_case,
            "create_request",
            {
                "participant_id": 4,
                "fund_id": 3,
                "category": "rent",
                "purpose": "Emergency rent assistance (demo)",
                "amount_usd": "300.00",
            },
        )
        assert not has_error, hfa_same_payload
        print_demo_step(
            "6d. Same Purpose/Amount Allowed in Different Nonprofit (Nonprofit 2)",
            hfa_same_payload,
        )

        # 7. Approval (atomic reservation, idempotency, invalid transitions).
        has_error, pay_pending = await call_tool(cb_fin, "record_payment", {"request_id": req_2_id})
        assert has_error and pay_pending["error"]["code"] == "INVALID_STATE_TRANSITION"
        print_demo_step("7a. Cannot Pay Pending Request", pay_pending)

        has_error, approved_res = await call_tool(
            cb_mgr, "approve_request", {"request_id": req_2_id}
        )
        assert not has_error and approved_res["fund_summary"]["available_usd"] == "$9,700.00"
        print_demo_step("7b. Request 2 Approved & Reserved ($9,700.00 left)", approved_res)

        has_error, approved_replay = await call_tool(
            cb_mgr, "approve_request", {"request_id": req_2_id}
        )
        assert not has_error and approved_replay["fund_summary"]["committed_usd"] == "$300.00"
        print_demo_step("7c. Repeat Approval Is Idempotent (no double-reserve)", approved_replay)

        has_error, reject_approved = await call_tool(
            cb_mgr, "reject_request", {"request_id": req_2_id, "reason": "Too late"}
        )
        assert has_error and reject_approved["error"]["code"] == "INVALID_STATE_TRANSITION"
        print_demo_step("7d. Cannot Reject Already-Approved Request", reject_approved)

        # 8. Payment (single execution).
        has_error, paid_res = await call_tool(
            cb_fin,
            "record_payment",
            {"request_id": req_2_id, "reference_code": "SIM-DEMO-001"},
        )
        assert not has_error and paid_res["fund_summary"]["available_usd"] == "$9,700.00"
        print_demo_step("8a. Payment Recorded (committed -> paid, $9,700.00 left)", paid_res)

        has_error, dup_pay = await call_tool(cb_fin, "record_payment", {"request_id": req_2_id})
        assert has_error and dup_pay["error"]["code"] == "PAYMENT_ALREADY_RECORDED"
        print_demo_step("8b. Duplicate Payment Blocked", dup_pay)

        has_error, approve_paid = await call_tool(
            cb_mgr, "approve_request", {"request_id": req_2_id}
        )
        assert has_error and approve_paid["error"]["code"] == "INVALID_STATE_TRANSITION"
        print_demo_step("8c. Cannot Approve Already-Paid Request", approve_paid)

        # 9. Reject leaves funding unchanged.
        has_error, rejected_res = await call_tool(
            cb_mgr, "reject_request", {"request_id": req_3_id, "reason": "Duplicate submission"}
        )
        assert not has_error and rejected_res["request"]["status"] == "Rejected"
        print_demo_step("9a. Request 3 Rejected", rejected_res)

        has_error, fund_2_summary = await call_tool(cb_mgr, "get_fund_summary", {"fund_id": 2})
        assert not has_error and fund_2_summary["totals"]["available_usd"] == "$2,500.00"
        print_demo_step("9b. Fund 2 Unchanged After Rejection ($2,500.00)", fund_2_summary)

        # 10. Insufficient funds: $9,800.00 requested when only $9,700.00 is available.
        has_error, req_9800 = await call_tool(
            cb_case,
            "create_request",
            {
                "participant_id": 2,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Large housing deposit (demo)",
                "amount_usd": "9800.00",
            },
        )
        assert not has_error and req_9800["request"]["status"] == "Pending"
        req_9800_id = req_9800["request"]["id"]
        print_demo_step("10a. $9,800.00 Request Created as Pending", req_9800)

        has_error, insuf_res = await call_tool(
            cb_mgr, "approve_request", {"request_id": req_9800_id}
        )
        assert has_error and insuf_res["error"]["code"] == "INSUFFICIENT_FUNDS"
        print_demo_step("10b. $9,800.00 Approval Blocked (only $9,700.00 left)", insuf_res)

        # 11. Final funding summary & tenant-isolated audit trail.
        has_error, final_summary = await call_tool(cb_fin, "get_fund_summary", {"fund_id": 1})
        assert not has_error
        assert final_summary["totals"]["available_usd"] == "$9,700.00"
        assert final_summary["totals"]["paid_usd"] == "$300.00"
        print_demo_step("11a. Final Fund 1 Summary (finance_staff_1)", final_summary)

        has_error, cb_audit = await call_tool(cb_fin, "list_audit_events", {"request_id": req_2_id})
        assert not has_error and len(cb_audit["audit_events"]) == 3
        print_demo_step("11b. Audit Trail for Request 2 (exactly 3 events)", cb_audit)

        has_error, hfa_audit = await call_tool(
            hfa_mgr, "list_audit_events", {"request_id": req_2_id}
        )
        assert not has_error and hfa_audit["audit_events"] == []
        print_demo_step("11c. Nonprofit 2 Sees Zero Audit Events for Request 2", hfa_audit)

        print("\n=== ALL DEMO CASES PASSED ===")


def main() -> None:
    anyio.run(run_demo)


if __name__ == "__main__":
    main()
