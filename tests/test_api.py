"""FastAPI HTTP integration tests sharing the same service layer as MCP."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database.seed import seed_database
from app.database.session import create_db_engine, reset_db_globals
from app.main import app


@pytest.fixture()
def api_client(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    get_settings.cache_clear()
    reset_db_globals()

    engine = create_db_engine(test_database_url)
    seed_database(engine, reset=True)
    engine.dispose()

    with TestClient(app) as client:
        yield client

    reset_db_globals()
    get_settings.cache_clear()


def test_http_health_and_auth_failures(api_client: TestClient) -> None:
    assert api_client.get("/health").status_code == 200

    # Verify Swagger OpenAPI exposes clear, named global auth schemes.
    openapi = api_client.get("/openapi.json").json()
    create_schema = openapi["components"]["schemas"]["CreateRequestExternalInput"]
    assert "idempotency_key" not in create_schema["properties"]
    security_schemes = openapi["components"]["securitySchemes"]
    assert "StaffIdentityHeader" in security_schemes
    assert security_schemes["StaffIdentityHeader"]["name"] == "X-Staff-Id"
    assert "OAuthBearerToken" in security_schemes
    # Protected endpoint carries security requirement automatically.
    assert openapi["paths"]["/requests"]["post"]["security"]

    # Verify Swagger OpenAPI groups endpoints by role and functionality.
    tag_names = [tag["name"] for tag in openapi["tags"]]
    assert tag_names == [
        "System & Identity",
        "Case Worker — Create Requests",
        "Program Manager — Approve & Reject",
        "Finance Staff — Payments",
        "All Staff — Read Requests",
        "All Staff — Read Participants",
        "All Staff — Read Funds & Summaries",
        "All Staff — Audit History",
    ]
    assert openapi["paths"]["/requests"]["post"]["tags"] == ["Case Worker — Create Requests"]
    assert openapi["paths"]["/requests/{request_id}/approve"]["post"]["tags"] == [
        "Program Manager — Approve & Reject"
    ]
    assert openapi["paths"]["/requests/{request_id}/reject"]["post"]["tags"] == [
        "Program Manager — Approve & Reject"
    ]
    assert openapi["paths"]["/requests/{request_id}/pay"]["post"]["tags"] == [
        "Finance Staff — Payments"
    ]
    assert openapi["paths"]["/requests"]["get"]["tags"] == ["All Staff — Read Requests"]
    assert openapi["paths"]["/participants"]["get"]["tags"] == ["All Staff — Read Participants"]
    assert openapi["paths"]["/funds"]["get"]["tags"] == ["All Staff — Read Funds & Summaries"]
    assert openapi["paths"]["/funding-summary"]["get"]["tags"] == [
        "All Staff — Read Funds & Summaries"
    ]
    assert openapi["paths"]["/audit-events"]["get"]["tags"] == ["All Staff — Audit History"]

    missing = api_client.get("/whoami")
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "IDENTITY_MISSING"

    unknown = api_client.get("/whoami", headers={"X-Staff-Id": "program_manager_999"})
    assert unknown.status_code == 401
    assert unknown.json()["error"]["code"] == "IDENTITY_UNKNOWN"

    raw_int = api_client.get("/whoami", headers={"X-Staff-Id": "1"})
    assert raw_int.status_code == 401
    assert raw_int.json()["error"]["code"] == "IDENTITY_UNKNOWN"

    valid_whoami = api_client.get("/whoami", headers={"X-Staff-Id": "case_worker_1"})
    assert valid_whoami.status_code == 200
    assert valid_whoami.json()["staff_id"] == 1
    assert valid_whoami.json()["staff_code"] == "case_worker_1"


def test_http_full_lifecycle_and_cross_tenant_protection(
    api_client: TestClient,
) -> None:
    create_resp = api_client.post(
        "/requests",
        headers={"X-Staff-Id": "case_worker_1"},
        json={
            "participant_id": 1,
            "fund_id": 1,
            "category": "rent",
            "purpose": "HTTP API rent assistance",
            "amount_usd": "250.00",
        },
    )
    assert create_resp.status_code == 201
    req_id = create_resp.json()["request"]["id"]
    assert isinstance(req_id, int)
    assert req_id == 2  # Seeded HFA request occupies ID 1.

    # Case worker cannot approve.
    forbidden = api_client.post(
        f"/requests/{req_id}/approve",
        headers={"X-Staff-Id": "case_worker_1"},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "FORBIDDEN_ROLE"

    # Own nonprofit lookup succeeds; cross-tenant lookup returns 404.
    assert (
        api_client.get(
            "/participants/1",
            headers={"X-Staff-Id": "case_worker_1"},
        ).status_code
        == 200
    )
    assert (
        api_client.get(
            "/funds/1",
            headers={"X-Staff-Id": "case_worker_1"},
        ).status_code
        == 200
    )
    assert (
        api_client.get(
            "/participants/4",
            headers={"X-Staff-Id": "case_worker_1"},
        ).status_code
        == 404
    )
    assert (
        api_client.get(
            "/funds/3",
            headers={"X-Staff-Id": "case_worker_1"},
        ).status_code
        == 404
    )

    cross = api_client.get(
        "/requests/1",
        headers={"X-Staff-Id": "program_manager_1"},
    )
    assert cross.status_code == 404
    assert cross.json()["error"]["code"] == "NOT_FOUND"

    # Extra field rejected.
    injected = api_client.post(
        "/requests",
        headers={"X-Staff-Id": "case_worker_1"},
        json={
            "participant_id": 1,
            "fund_id": 1,
            "category": "rent",
            "purpose": "Injected role test",
            "amount_usd": "50.00",
            "role": "program_manager",
        },
    )
    assert injected.status_code == 422
    assert injected.json()["error"]["code"] == "VALIDATION_ERROR"

    # Approve and pay.
    approve_resp = api_client.post(
        f"/requests/{req_id}/approve",
        headers={"X-Staff-Id": "program_manager_1"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["fund_summary"]["available_usd"] == "$9,750.00"
    assert "available_cents" not in approve_resp.json()["fund_summary"]
    assert "amount_cents" not in approve_resp.json()["request"]

    pay_resp = api_client.post(
        f"/requests/{req_id}/pay",
        headers={"X-Staff-Id": "finance_staff_1"},
        json={"reference_code": "SIM-HTTP-01"},
    )
    assert pay_resp.status_code == 200
    assert isinstance(pay_resp.json()["payment"]["id"], int)
    summary = pay_resp.json()["fund_summary"]
    assert summary["paid_usd"] == "$250.00"
    assert summary["committed_usd"] == "$0.00"
    assert summary["available_usd"] == "$9,750.00"
    assert "paid_cents" not in summary
    assert "amount_cents" not in pay_resp.json()["payment"]


def test_http_create_request_auto_idempotency_key_duplicate_and_validation(
    api_client: TestClient,
) -> None:
    payload = {
        "participant_id": 1,
        "fund_id": 1,
        "category": "rent",
        "purpose": "HTTP idempotent rent assistance",
        "amount_usd": "175.00",
    }
    first_resp = api_client.post("/requests", headers={"X-Staff-Id": "case_worker_1"}, json=payload)
    assert first_resp.status_code == 201
    first_request = first_resp.json()["request"]
    auto_key = first_request["idempotency_key"]
    assert auto_key.startswith("req-")

    # Resubmitting identical payload (even with different casing/spacing) returns 409 REQUEST_ALREADY_EXISTS.
    dup_resp = api_client.post(
        "/requests",
        headers={"X-Staff-Id": "case_worker_1"},
        json={**payload, "purpose": "  http   idempotent rent assistance "},
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "REQUEST_ALREADY_EXISTS"
    assert dup_resp.json()["error"]["message"] == "Request already exists."
    assert dup_resp.json()["error"]["details"]["existing_request_id"] == first_request["id"]

    cb_requests = api_client.get("/requests", headers={"X-Staff-Id": "case_worker_1"}).json()
    assert [r["id"] for r in cb_requests] == [first_request["id"]]

    # Client-supplied idempotency_key is NOT accepted in request body (extra="forbid").
    client_key_resp = api_client.post(
        "/requests",
        headers={"X-Staff-Id": "case_worker_1"},
        json={**payload, "idempotency_key": "manual-key-not-allowed"},
    )
    assert client_key_resp.status_code == 422
    assert client_key_resp.json()["error"]["code"] == "VALIDATION_ERROR"

    # Same participant + fund with a different purpose or amount succeeds with a new key.
    different_resp = api_client.post(
        "/requests",
        headers={"X-Staff-Id": "case_worker_1"},
        json={**payload, "purpose": "June rent assistance"},
    )
    assert different_resp.status_code == 201
    assert different_resp.json()["request"]["idempotency_key"] != auto_key

    # Same payload in a different nonprofit does not collide.
    other_tenant_resp = api_client.post(
        "/requests",
        headers={"X-Staff-Id": "case_worker_2"},
        json={
            "participant_id": 4,
            "fund_id": 3,
            "category": "rent",
            "purpose": "HTTP idempotent rent assistance",
            "amount_usd": "175.00",
        },
    )
    assert other_tenant_resp.status_code == 201
    assert other_tenant_resp.json()["request"]["id"] != first_request["id"]

    # Zero or negative amount surfaces explicit message directly in error.message.
    for non_positive in ("0.00", "-10.00"):
        bad_amount_resp = api_client.post(
            "/requests",
            headers={"X-Staff-Id": "case_worker_1"},
            json={
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Non-positive amount test",
                "amount_usd": non_positive,
            },
        )
        assert bad_amount_resp.status_code == 422
        assert bad_amount_resp.json()["error"]["code"] == "VALIDATION_ERROR"
        assert bad_amount_resp.json()["error"]["message"] == "Amount must be greater than zero."


def test_centralized_error_responses_for_http_and_unexpected_errors(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unknown route returns canonical NOT_FOUND envelope (not FastAPI default detail body).
    unknown_route = api_client.get("/does-not-exist")
    assert unknown_route.status_code == 404
    assert unknown_route.json()["error"]["code"] == "NOT_FOUND"

    # Unsupported method returns canonical METHOD_NOT_ALLOWED envelope.
    wrong_method = api_client.delete("/funds")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "METHOD_NOT_ALLOWED"

    # Unexpected internal error returns safe canonical INTERNAL_ERROR without leaking traceback.
    from app.services.funding_service import FundingService

    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("sensitive internal detail should never leak")

    monkeypatch.setattr(FundingService, "list_funds", explode)
    with TestClient(app, raise_server_exceptions=False) as safe_client:
        internal_error = safe_client.get("/funds", headers={"X-Staff-Id": "case_worker_1"})
    assert internal_error.status_code == 500
    assert internal_error.json() == {
        "success": False,
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "An unexpected internal error occurred.",
            "details": {},
        },
    }
    assert "sensitive internal detail" not in internal_error.text


def test_centralized_error_response_for_mcp_unexpected_and_unknown_tool(
    session_factory,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.mcp.server import build_mcp_server
    from app.mcp.tools import _build_error_result, _execute_tool, validate_tool_arguments
    from app.services.funding_service import FundingService

    # Ensure all 13 tools are registered on MCPServer.
    build_mcp_server()

    try:
        validate_tool_arguments("nonexistent_tool", {})
    except Exception as raised_error:
        unknown_tool = _build_error_result(raised_error, source_context="mcp:nonexistent_tool")
    else:  # pragma: no cover
        raise AssertionError("Expected NotFoundError for unknown tool")
    assert unknown_tool.is_error is True
    assert unknown_tool.structured_content is not None
    assert unknown_tool.structured_content["error"]["code"] == "NOT_FOUND"

    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("internal db secret")

    monkeypatch.setattr(FundingService, "list_funds", explode)
    internal_tool_error = _execute_tool(
        "list_funds",
        lambda service, staff: {"funds": service.list_funds(staff)},
        staff_id="case_worker_1",
        session_factory=session_factory,
    )
    assert internal_tool_error.is_error is True
    assert internal_tool_error.structured_content == {
        "success": False,
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "An unexpected internal error occurred.",
            "details": {},
        },
    }
