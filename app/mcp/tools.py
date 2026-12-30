"""Community Bridge MCP tools registered with third-party ``fastmcp`` (``@mcp.tool``).

Architecture rules:
- Zero business logic here (every tool delegates to ``FundingService``).
- Zero direct database access (no imports from ``sqlalchemy``, ``app.database``, or ``app.models``).
- All errors are translated centrally via ``app.error_handler.translate_exception``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp import types

from app.auth.errors import NotFoundError, ValidationDomainError
from app.config import get_settings
from app.error_handler import translate_exception
from app.schemas import (
    ApproveRequestInput,
    CreateRequestExternalInput,
    GetFundInput,
    GetFundSummaryInput,
    GetParticipantInput,
    GetRequestInput,
    ListAuditEventsInput,
    ListParticipantsInput,
    ListRequestsInput,
    RecordPaymentInput,
    RejectRequestInput,
)
from app.services.funding_service import FundingService
from app.services.runner import execute_as_staff

# Populated automatically during registration so FastMCP middleware can reject
# unknown tool names and unexpected/injected argument keys (e.g. role, nonprofit_id).
TOOL_ALLOWED_ARGS: dict[str, frozenset[str]] = {}


def _build_success_result(response_payload: dict[str, Any]) -> ToolResult:
    return ToolResult(
        content=[
            types.TextContent(
                type="text",
                text=json.dumps(response_payload, indent=2),
            )
        ],
        structured_content=response_payload,
        is_error=False,
    )


def _build_error_result(
    raised_error: BaseException,
    *,
    source_context: str,
) -> ToolResult:
    _http_status, error_payload = translate_exception(
        raised_error,
        source_context=source_context,
    )
    return ToolResult(
        content=[
            types.TextContent(
                type="text",
                text=json.dumps(error_payload, indent=2),
            )
        ],
        structured_content=error_payload,
        is_error=True,
    )


def _execute_tool(
    tool_name: str,
    operation: Callable[[FundingService, Any], dict[str, Any]],
    *,
    staff_id: str | None = None,
    session_factory: Callable[[], Any] | None = None,
) -> ToolResult:
    """Resolve caller identity via the service runner and catch all errors centrally."""
    configured_staff_id = staff_id if staff_id is not None else get_settings().staff_id
    runner_kwargs: dict[str, Any] = {}
    if session_factory is not None:
        runner_kwargs["session_factory"] = session_factory

    try:
        response_payload = execute_as_staff(
            configured_staff_id,
            operation,
            **runner_kwargs,
        )
        return _build_success_result(response_payload)
    except Exception as raised_error:
        return _build_error_result(raised_error, source_context=f"mcp:{tool_name}")


def register_tools(mcp_server: FastMCP) -> None:
    """Register all 12 Community Bridge tools on ``mcp_server`` via ``@mcp_server.tool``."""
    TOOL_ALLOWED_ARGS.clear()

    def _track(tool_name: str, allowed_params: list[str]) -> None:
        TOOL_ALLOWED_ARGS[tool_name] = frozenset(allowed_params)

    # ------------------------------------------------------------------
    # Request Management Tools
    # ------------------------------------------------------------------

    _track(
        "create_request",
        [
            "participant_id",
            "fund_id",
            "category",
            "purpose",
            "amount_usd",
        ],
    )

    @mcp_server.tool(
        name="create_request",
        tags={"case_worker", "requests", "write"},
        description=(
            "Create a new Pending assistance request (Case Worker only). "
            "Automatically derives a unique idempotency_key from the request fields; "
            "resubmitting the exact same request returns REQUEST_ALREADY_EXISTS. "
            "Does not reserve money. Provide amount_usd as a positive decimal string "
            "(e.g. '300.00'); stored and calculated in exact USD (NUMERIC(12, 2) / Decimal)."
        ),
    )
    def create_request(
        participant_id: int,
        fund_id: int,
        category: str,
        purpose: str,
        amount_usd: str,
    ) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            external_input = CreateRequestExternalInput.model_validate(
                {
                    "participant_id": participant_id,
                    "fund_id": fund_id,
                    "category": category,
                    "purpose": purpose,
                    "amount_usd": amount_usd,
                }
            )
            created_request = funding_service.create_request(
                current_staff, external_input.to_internal_input()
            )
            return {"request": created_request.model_dump(mode="json")}

        return _execute_tool("create_request", _operation)

    _track("approve_request", ["request_id"])

    @mcp_server.tool(
        name="approve_request",
        tags={"program_manager", "requests", "write"},
        description=(
            "Approve a Pending request (Program Manager only), atomically reserving the full "
            "amount against the fund if sufficient balance is available. "
            "Idempotent: repeating on an already-Approved request returns the existing state "
            "with no duplicate reservation."
        ),
    )
    def approve_request(request_id: int) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = ApproveRequestInput.model_validate({"request_id": request_id})
            approved_request, updated_fund_summary = funding_service.approve_request(
                current_staff, validated_input
            )
            return {
                "request": approved_request.model_dump(mode="json"),
                "fund_summary": updated_fund_summary.model_dump(mode="json"),
            }

        return _execute_tool("approve_request", _operation)

    _track("reject_request", ["request_id", "reason"])

    @mcp_server.tool(
        name="reject_request",
        tags={"program_manager", "requests", "write"},
        description=(
            "Reject a Pending request (Program Manager only). Leaves funding balances unchanged."
        ),
    )
    def reject_request(request_id: int, reason: str | None = None) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = RejectRequestInput.model_validate(
                {"request_id": request_id, "reason": reason}
            )
            rejected_request = funding_service.reject_request(current_staff, validated_input)
            return {"request": rejected_request.model_dump(mode="json")}

        return _execute_tool("reject_request", _operation)

    _track("record_payment", ["request_id", "reference_code"])

    @mcp_server.tool(
        name="record_payment",
        tags={"finance_staff", "payments", "write"},
        description=(
            "Record a simulated full-amount payment for an Approved request (Finance Staff only). "
            "Moves funds from committed to paid once without reducing available funding again."
        ),
    )
    def record_payment(request_id: int, reference_code: str | None = None) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = RecordPaymentInput.model_validate(
                {"request_id": request_id, "reference_code": reference_code}
            )
            paid_request, recorded_payment, updated_fund_summary = funding_service.record_payment(
                current_staff, validated_input
            )
            return {
                "request": paid_request.model_dump(mode="json"),
                "payment": recorded_payment.model_dump(mode="json"),
                "fund_summary": updated_fund_summary.model_dump(mode="json"),
            }

        return _execute_tool("record_payment", _operation)

    # ------------------------------------------------------------------
    # Query Tools
    # ------------------------------------------------------------------

    _track("get_request", ["request_id"])

    @mcp_server.tool(
        name="get_request",
        tags={"all_staff", "requests", "read"},
        description=(
            "Get details for a specific request and its payment record (if paid) "
            "within the caller's nonprofit."
        ),
    )
    def get_request(request_id: int) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = GetRequestInput.model_validate({"request_id": request_id})
            assistance_request, payment_record = funding_service.get_request(
                current_staff, validated_input
            )
            return {
                "request": assistance_request.model_dump(mode="json"),
                "payment": (payment_record.model_dump(mode="json") if payment_record else None),
            }

        return _execute_tool("get_request", _operation)

    _track("list_requests", ["status", "fund_id", "participant_id"])

    @mcp_server.tool(
        name="list_requests",
        tags={"all_staff", "requests", "read"},
        description=(
            "List assistance requests in the caller's nonprofit with optional "
            "status, fund, or participant filters."
        ),
    )
    def list_requests(
        status: str | None = None,
        fund_id: int | None = None,
        participant_id: int | None = None,
    ) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = ListRequestsInput.model_validate(
                {
                    "status": status,
                    "fund_id": fund_id,
                    "participant_id": participant_id,
                }
            )
            matching_requests = funding_service.list_requests(current_staff, validated_input)
            return {"requests": [request.model_dump(mode="json") for request in matching_requests]}

        return _execute_tool("list_requests", _operation)

    _track("get_participant", ["participant_id"])

    @mcp_server.tool(
        name="get_participant",
        tags={"all_staff", "participants", "read"},
        description=("Get details for a specific participant belonging to the caller's nonprofit."),
    )
    def get_participant(participant_id: int) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = GetParticipantInput.model_validate({"participant_id": participant_id})
            participant = funding_service.get_participant(current_staff, validated_input)
            return {"participant": participant.model_dump(mode="json")}

        return _execute_tool("get_participant", _operation)

    _track("list_participants", ["query"])

    @mcp_server.tool(
        name="list_participants",
        tags={"all_staff", "participants", "read"},
        description=(
            "List or search participants belonging to the caller's nonprofit. "
            "Accessible to all staff roles."
        ),
    )
    def list_participants(query: str | None = None) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = ListParticipantsInput.model_validate({"query": query})
            matching_participants = funding_service.list_participants(
                current_staff, validated_input
            )
            return {
                "participants": [
                    participant.model_dump(mode="json") for participant in matching_participants
                ]
            }

        return _execute_tool("list_participants", _operation)

    _track("get_fund", ["fund_id"])

    @mcp_server.tool(
        name="get_fund",
        tags={"all_staff", "funds", "read"},
        description=(
            "Get details and live USD balances for a specific fund in the caller's nonprofit."
        ),
    )
    def get_fund(fund_id: int) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = GetFundInput.model_validate({"fund_id": fund_id})
            fund_summary = funding_service.get_fund(current_staff, validated_input)
            return {"fund": fund_summary.model_dump(mode="json")}

        return _execute_tool("get_fund", _operation)

    _track("list_funds", [])

    @mcp_server.tool(
        name="list_funds",
        tags={"all_staff", "funds", "read"},
        description=("List all grant funds and live USD balances for the caller's nonprofit."),
    )
    def list_funds() -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            nonprofit_funds = funding_service.list_funds(current_staff)
            return {"funds": [fund.model_dump(mode="json") for fund in nonprofit_funds]}

        return _execute_tool("list_funds", _operation)

    _track("get_fund_summary", ["fund_id"])

    @mcp_server.tool(
        name="get_fund_summary",
        tags={"all_staff", "funds", "read"},
        description=(
            "Get aggregated fund statistics (allocated, committed, paid, available) "
            "for one fund or all funds in the caller's nonprofit."
        ),
    )
    def get_fund_summary(fund_id: int | None = None) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = GetFundSummaryInput.model_validate({"fund_id": fund_id})
            funding_summary = funding_service.get_funding_summary(
                current_staff, fund_id=validated_input.fund_id
            )
            return funding_summary.model_dump(mode="json")

        return _execute_tool("get_fund_summary", _operation)

    _track("list_audit_events", ["request_id", "action", "limit"])

    @mcp_server.tool(
        name="list_audit_events",
        tags={"all_staff", "audit", "read"},
        description=(
            "List immutable append-only audit events belonging to the caller's nonprofit, "
            "with optional request_id and action filters."
        ),
    )
    def list_audit_events(
        request_id: int | None = None,
        action: str | None = None,
        limit: int = 50,
    ) -> ToolResult:
        def _operation(funding_service: FundingService, current_staff: Any) -> dict[str, Any]:
            validated_input = ListAuditEventsInput.model_validate(
                {"request_id": request_id, "action": action, "limit": limit}
            )
            audit_events = funding_service.list_audit_events(current_staff, validated_input)
            return {"audit_events": [event.model_dump(mode="json") for event in audit_events]}

        return _execute_tool("list_audit_events", _operation)


def validate_tool_arguments(
    tool_name: str,
    tool_arguments: dict[str, Any] | None,
) -> None:
    """Reject unknown tool names and unexpected/injected argument keys."""
    if tool_name not in TOOL_ALLOWED_ARGS:
        raise NotFoundError(
            f"Unknown tool: '{tool_name}'.",
            details={"tool_name": tool_name},
        )
    allowed_keys = TOOL_ALLOWED_ARGS[tool_name]
    provided_keys = set((tool_arguments or {}).keys())
    unexpected_keys = sorted(provided_keys - allowed_keys)
    if unexpected_keys:
        raise ValidationDomainError(
            f"Unexpected argument(s) for tool '{tool_name}': {', '.join(unexpected_keys)}.",
            details={"unexpected_arguments": unexpected_keys},
        )
