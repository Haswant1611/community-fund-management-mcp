"""End-to-end test invoking the real stdio MCP server subprocess via official MCP client."""

from __future__ import annotations

import os
import sys
from typing import Any

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import PROJECT_ROOT
from app.database.seed import seed_database
from app.database.session import create_db_engine


def _server_params(database_url: str, staff_id: str | None) -> StdioServerParameters:
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    env["PYTHONUNBUFFERED"] = "1"
    if staff_id is None:
        # Explicitly pass an empty string so load_dotenv(..., override=False)
        # does not silently fall back to STAFF_ID from the local .env file.
        env["STAFF_ID"] = ""
    else:
        env["STAFF_ID"] = staff_id
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp.server"],
        env=env,
        cwd=str(PROJECT_ROOT),
    )


async def _call_tool(
    database_url: str,
    staff_id: str | None,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any]]:
    async with stdio_client(_server_params(database_url, staff_id)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments or {})
            assert result.structured_content is not None
            return bool(result.is_error), dict(result.structured_content)


def test_mcp_stdio_end_to_end_lifecycle(test_database_url: str) -> None:
    engine = create_db_engine(test_database_url)
    seed_database(engine, reset=True)
    engine.dispose()

    async def scenario() -> None:
        # 1. Discover all 12 tools over real stdio transport.
        async with stdio_client(_server_params(test_database_url, "case_worker_1")) as (
            read,
            write,
        ):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                names = {t.name for t in tools_resp.tools}
                assert names == {
                    "create_request",
                    "approve_request",
                    "reject_request",
                    "record_payment",
                    "get_request",
                    "list_requests",
                    "get_participant",
                    "list_participants",
                    "get_fund",
                    "list_funds",
                    "get_fund_summary",
                    "list_audit_events",
                }

                # Lookup own participant and fund inside same session.
                part_res = await session.call_tool("get_participant", {"participant_id": 1})
                assert not part_res.is_error
                assert part_res.structured_content is not None
                assert part_res.structured_content["participant"]["id"] == 1

                fund_res = await session.call_tool("get_fund", {"fund_id": 1})
                assert not fund_res.is_error
                assert fund_res.structured_content is not None
                assert fund_res.structured_content["fund"]["allocated_usd"] == "$10,000.00"
                assert "allocated_cents" not in fund_res.structured_content["fund"]

        # 2. Missing identity rejected.
        is_err, payload = await _call_tool(test_database_url, None, "list_funds")
        assert is_err is True
        assert payload["error"]["code"] == "IDENTITY_MISSING"

        # 3. Extra injected role argument rejected.
        is_err, payload = await _call_tool(
            test_database_url,
            "case_worker_1",
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Attempted privilege escalation",
                "amount_usd": "300.00",
                "role": "program_manager",
            },
        )
        assert is_err is True
        assert payload["error"]["code"] == "VALIDATION_ERROR"

        # 4. Case worker (case_worker_1) creates $300.00 request (idempotency_key auto-derived).
        is_err, created = await _call_tool(
            test_database_url,
            "case_worker_1",
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "E2E MCP rent assistance",
                "amount_usd": "300.00",
            },
        )
        assert is_err is False
        req_id = created["request"]["id"]
        assert isinstance(req_id, int)
        assert created["request"]["status"] == "Pending"
        assert created["request"]["idempotency_key"].startswith("req-")

        # 4b. Resubmitting the same payload fails cleanly with REQUEST_ALREADY_EXISTS.
        is_err, duplicate = await _call_tool(
            test_database_url,
            "case_worker_1",
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "  e2e   mcp rent assistance ",
                "amount_usd": "300.00",
            },
        )
        assert is_err is True
        assert duplicate["error"]["code"] == "REQUEST_ALREADY_EXISTS"
        assert duplicate["error"]["message"] == "Request already exists."
        assert duplicate["error"]["details"]["existing_request_id"] == req_id

        # 4c. Client-supplied idempotency_key argument is rejected (auto-derived server-side).
        is_err, extra_key_err = await _call_tool(
            test_database_url,
            "case_worker_1",
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "E2E MCP extra key attempt",
                "amount_usd": "350.00",
                "idempotency_key": "should-be-rejected",
            },
        )
        assert is_err is True
        assert extra_key_err["error"]["code"] == "VALIDATION_ERROR"

        # 4d. Zero amount returns explicit top-level validation message over MCP.
        is_err, zero_err = await _call_tool(
            test_database_url,
            "case_worker_1",
            "create_request",
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Zero amount validation check",
                "amount_usd": "0.00",
            },
        )
        assert is_err is True
        assert zero_err["error"]["code"] == "VALIDATION_ERROR"
        assert zero_err["error"]["message"] == "Amount must be greater than zero."

        # 5. Case worker cannot approve.
        is_err, denied = await _call_tool(
            test_database_url,
            "case_worker_1",
            "approve_request",
            {"request_id": req_id},
        )
        assert is_err is True
        assert denied["error"]["code"] == "FORBIDDEN_ROLE"

        # 6. Program manager (staff ID 2) cannot access another nonprofit's request (ID 1).
        is_err, cross = await _call_tool(
            test_database_url,
            "program_manager_1",
            "get_request",
            {"request_id": 1},
        )
        assert is_err is True
        assert cross["error"]["code"] == "NOT_FOUND"

        # 7. Program manager approves request (and repeat call is idempotent).
        is_err, approved = await _call_tool(
            test_database_url,
            "program_manager_1",
            "approve_request",
            {"request_id": req_id},
        )
        assert is_err is False
        assert approved["request"]["status"] == "Approved"
        assert approved["fund_summary"]["available_usd"] == "$9,700.00"
        assert approved["fund_summary"]["committed_usd"] == "$300.00"
        assert "available_cents" not in approved["fund_summary"]

        is_err, approved_replay = await _call_tool(
            test_database_url,
            "program_manager_1",
            "approve_request",
            {"request_id": req_id},
        )
        assert is_err is False
        assert approved_replay["request"]["id"] == req_id
        assert approved_replay["request"]["status"] == "Approved"
        assert approved_replay["fund_summary"]["committed_usd"] == "$300.00"

        # 8. Finance staff (staff ID 3) records payment.
        is_err, paid = await _call_tool(
            test_database_url,
            "finance_staff_1",
            "record_payment",
            {"request_id": req_id, "reference_code": "SIM-E2E-01"},
        )
        assert is_err is False
        assert paid["request"]["status"] == "Paid"
        assert isinstance(paid["payment"]["id"], int)
        assert paid["fund_summary"]["paid_usd"] == "$300.00"
        assert paid["fund_summary"]["committed_usd"] == "$0.00"
        assert paid["fund_summary"]["available_usd"] == "$9,700.00"
        assert "amount_cents" not in paid["payment"]

        # 9. Retry payment fails cleanly with zero duplicate effect.
        is_err, dup = await _call_tool(
            test_database_url,
            "finance_staff_1",
            "record_payment",
            {"request_id": req_id},
        )
        assert is_err is True
        assert dup["error"]["code"] == "PAYMENT_ALREADY_RECORDED"

        # 10. Final funding summary matches exact math (USD only in output).
        is_err, summary = await _call_tool(
            test_database_url,
            "finance_staff_1",
            "get_fund_summary",
            {"fund_id": 1},
        )
        assert is_err is False
        assert summary["totals"]["allocated_usd"] == "$10,000.00"
        assert summary["totals"]["committed_usd"] == "$0.00"
        assert summary["totals"]["paid_usd"] == "$300.00"
        assert summary["totals"]["available_usd"] == "$9,700.00"
        assert "allocated_cents" not in summary["totals"]

        # 11. Append-only audit trail has exactly 3 events (no dup from idempotent retries).
        is_err, audit_resp = await _call_tool(
            test_database_url,
            "finance_staff_1",
            "list_audit_events",
            {"request_id": req_id},
        )
        assert is_err is False
        assert {event["action"] for event in audit_resp["audit_events"]} == {
            "request_created",
            "request_approved",
            "payment_recorded",
        }
        assert len(audit_resp["audit_events"]) == 3

    anyio.run(scenario)
