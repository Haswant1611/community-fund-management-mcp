"""FastAPI HTTP integration sharing the exact same FundingService layer as MCP.

Note on identity:
For local development/testing, ``X-Staff-Id`` resolves the caller server-side
against the ``staff`` table. In production, replace ``get_current_staff`` with
OAuth 2.1 / JWT verification.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Body, Depends, FastAPI, Query, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.auth.errors import AppError
from app.auth.identity import AuthenticatedStaff, resolve_staff_identity
from app.auth.jwt_auth import resolve_jwt_identity
from app.config import configure_logging, get_settings
from app.database.session import get_db
from app.error_handler import translate_exception
from app.models import RequestStatus
from app.schemas import (
    ApproveRequestInput,
    AuditEventOut,
    CreateRequestExternalInput,
    FundingSummaryOut,
    FundSummaryOut,
    GetFundInput,
    GetFundSummaryInput,
    GetParticipantInput,
    GetRequestInput,
    ListAuditEventsInput,
    ListParticipantsInput,
    ListRequestsInput,
    ParticipantOut,
    PaymentOut,
    RecordPaymentInput,
    RejectRequestInput,
    RequestOut,
    StaffIdentityOut,
    StrictInput,
)
from app.services.funding_service import FundingService


class RejectBody(StrictInput):
    reason: str | None = None


class PaymentBody(StrictInput):
    reference_code: str | None = None


logger = configure_logging()

# Swagger UI global "Authorize" security schemes with clear, human-readable names.
# auto_error=False lets our centralized error handler return the canonical 401 JSON envelope.
staff_id_header_scheme = APIKeyHeader(
    name="X-Staff-Id",
    scheme_name="StaffIdentityHeader",
    auto_error=False,
    description=(
        "Enter your unique staff code (`<role>_<nonprofit_id>`, used in default AUTH_MODE=fixture).\n\n"
        "**Community Bridge (nonprofit `1`):**\n"
        "- `case_worker_1` — Maya Patel (Case Worker: create & read)\n"
        "- `program_manager_1` — Jordan Lee (Program Manager: approve, reject & read)\n"
        "- `finance_staff_1` — Samira Chen (Finance Staff: record payment & read)\n\n"
        "**Harborview Family Aid (nonprofit `2`):**\n"
        "- `case_worker_2` — Priya Nair (Case Worker)\n"
        "- `program_manager_2` — Carlos Diaz (Program Manager)\n"
        "- `finance_staff_2` — Hannah Kim (Finance Staff)"
    ),
)
bearer_jwt_scheme = HTTPBearer(
    scheme_name="OAuthBearerToken",
    auto_error=False,
    description=(
        "Paste an OAuth 2.1 / OIDC JWT access token "
        "(used only when AUTH_MODE=jwt; leave empty in default fixture mode)."
    ),
)

OPENAPI_TAGS = [
    {
        "name": "System & Identity",
        "description": (
            "Service health check (public) and authenticated caller identity inspection "
            "(HTTP helper; no matching MCP tool)."
        ),
    },
    {
        "name": "Case Worker — Create Requests",
        "description": (
            "**Allowed role:** `case_worker` only. Create new Pending assistance requests "
            "using USD decimal strings (`amount_usd`).\n\n"
            "**Matching MCP tool:** `create_request`"
        ),
    },
    {
        "name": "Program Manager — Approve & Reject",
        "description": (
            "**Allowed role:** `program_manager` only. Approve Pending requests "
            "(atomic budget reservation, idempotent) or reject Pending requests.\n\n"
            "**Matching MCP tools:** `approve_request`, `reject_request`"
        ),
    },
    {
        "name": "Finance Staff — Payments",
        "description": (
            "**Allowed role:** `finance_staff` only. Record a single simulated full-amount "
            "payment for an Approved request (`committed` → `paid`).\n\n"
            "**Matching MCP tool:** `record_payment`"
        ),
    },
    {
        "name": "All Staff — Read Requests",
        "description": (
            "**Allowed roles:** `case_worker`, `program_manager`, `finance_staff`. "
            "List and inspect assistance requests scoped to the caller's nonprofit.\n\n"
            "**Matching MCP tools:** `list_requests`, `get_request`"
        ),
    },
    {
        "name": "All Staff — Read Participants",
        "description": (
            "**Allowed roles:** `case_worker`, `program_manager`, `finance_staff`. "
            "Search and view participants scoped to the caller's nonprofit.\n\n"
            "**Matching MCP tools:** `list_participants`, `get_participant`"
        ),
    },
    {
        "name": "All Staff — Read Funds & Summaries",
        "description": (
            "**Allowed roles:** `case_worker`, `program_manager`, `finance_staff`. "
            "Inspect funds, live USD balances, and aggregated funding totals scoped to "
            "the caller's nonprofit.\n\n"
            "**Matching MCP tools:** `list_funds`, `get_fund`, `get_fund_summary`"
        ),
    },
    {
        "name": "All Staff — Audit History",
        "description": (
            "**Allowed roles:** `case_worker`, `program_manager`, `finance_staff`. "
            "Read immutable append-only audit events scoped to the caller's nonprofit.\n\n"
            "**Matching MCP tool:** `list_audit_events`"
        ),
    },
]

app = FastAPI(
    title="Community Bridge — Emergency Assistance Funding API",
    version=__version__,
    description=(
        "HTTP adapter sharing the same service layer, RBAC, tenant isolation, "
        "and atomic PostgreSQL budget reservations as the stdio MCP server. "
        "Endpoints and their matching MCP tools are grouped below by role and functionality. "
        "Click **Authorize** once to apply `X-Staff-Id` (or Bearer JWT) to every request. "
        "All amounts are stored, calculated, entered, and displayed in exact **USD** (`NUMERIC(12, 2)` / `Decimal`)."
    ),
    openapi_tags=OPENAPI_TAGS,
)


@app.middleware("http")
async def centralized_error_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Catch any unhandled exception across the HTTP pipeline and return canonical JSON."""
    try:
        return await call_next(request)
    except Exception as unhandled_error:
        status_code, error_payload = translate_exception(
            unhandled_error,
            source_context=f"{request.method} {request.url.path}",
        )
        return JSONResponse(status_code=status_code, content=error_payload)


@app.exception_handler(AppError)
async def handle_app_error(request: Request, app_error: AppError) -> JSONResponse:
    status_code, error_payload = translate_exception(
        app_error, source_context=f"{request.method} {request.url.path}"
    )
    return JSONResponse(status_code=status_code, content=error_payload)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    request: Request, validation_error: RequestValidationError
) -> JSONResponse:
    status_code, error_payload = translate_exception(
        validation_error, source_context=f"{request.method} {request.url.path}"
    )
    return JSONResponse(status_code=status_code, content=error_payload)


@app.exception_handler(StarletteHTTPException)
async def handle_http_exception(
    request: Request, http_error: StarletteHTTPException
) -> JSONResponse:
    status_code, error_payload = translate_exception(
        http_error, source_context=f"{request.method} {request.url.path}"
    )
    return JSONResponse(status_code=status_code, content=error_payload)


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, unexpected_error: Exception) -> JSONResponse:
    status_code, error_payload = translate_exception(
        unexpected_error, source_context=f"{request.method} {request.url.path}"
    )
    return JSONResponse(status_code=status_code, content=error_payload)


def get_current_staff(
    db_session: Annotated[Session, Depends(get_db)],
    x_staff_id: Annotated[str | None, Security(staff_id_header_scheme)] = None,
    bearer_credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(bearer_jwt_scheme)
    ] = None,
) -> AuthenticatedStaff:
    """Resolve caller identity from X-Staff-Id (fixture mode) or Bearer JWT (jwt mode)."""
    settings = get_settings()
    if settings.auth_mode == "jwt":
        authorization_header = (
            f"{bearer_credentials.scheme} {bearer_credentials.credentials}"
            if bearer_credentials is not None
            else None
        )
        return resolve_jwt_identity(db_session, authorization_header, settings)
    return resolve_staff_identity(db_session, x_staff_id)


def get_funding_service(
    db_session: Annotated[Session, Depends(get_db)],
) -> FundingService:
    return FundingService(db_session)


@app.get(
    "/health",
    tags=["System & Identity"],
    summary="Health check",
    description="Public liveness check (no authentication required).",
)
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get(
    "/whoami",
    response_model=StaffIdentityOut,
    tags=["System & Identity"],
    summary="Get caller identity",
    description=(
        "All authenticated roles. Returns the server-resolved staff identity, role, "
        "and nonprofit (HTTP helper only; no MCP tool)."
    ),
)
def whoami(
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
) -> StaffIdentityOut:
    return funding_service.whoami(current_staff)


@app.get(
    "/participants",
    response_model=list[ParticipantOut],
    tags=["All Staff — Read Participants"],
    summary="List participants",
    description=(
        "All staff roles. List or search participants in the caller's nonprofit. "
        "**MCP tool:** `list_participants`"
    ),
)
def list_participants(
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
    query: Annotated[str | None, Query(max_length=120)] = None,
) -> list[ParticipantOut]:
    return funding_service.list_participants(current_staff, ListParticipantsInput(query=query))


@app.get(
    "/participants/{participant_id}",
    response_model=ParticipantOut,
    tags=["All Staff — Read Participants"],
    summary="Get participant details",
    description=(
        "All staff roles. Get one participant in the caller's nonprofit. "
        "**MCP tool:** `get_participant`"
    ),
)
def get_participant(
    participant_id: int,
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
) -> ParticipantOut:
    return funding_service.get_participant(
        current_staff, GetParticipantInput(participant_id=participant_id)
    )


@app.get(
    "/funds",
    response_model=list[FundSummaryOut],
    tags=["All Staff — Read Funds & Summaries"],
    summary="List funds",
    description=(
        "All staff roles. List all funds with live USD balances in the caller's nonprofit. "
        "**MCP tool:** `list_funds`"
    ),
)
def list_funds(
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
) -> list[FundSummaryOut]:
    return funding_service.list_funds(current_staff)


@app.get(
    "/funds/{fund_id}",
    response_model=FundSummaryOut,
    tags=["All Staff — Read Funds & Summaries"],
    summary="Get fund details",
    description=(
        "All staff roles. Get details and live USD balances for one fund in the caller's nonprofit. "
        "**MCP tool:** `get_fund`"
    ),
)
def get_fund(
    fund_id: int,
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
) -> FundSummaryOut:
    return funding_service.get_fund(current_staff, GetFundInput(fund_id=fund_id))


@app.get(
    "/funding-summary",
    response_model=FundingSummaryOut,
    tags=["All Staff — Read Funds & Summaries"],
    summary="Get funding summary",
    description=(
        "All staff roles. Get aggregated USD funding totals for one fund or all funds "
        "in the caller's nonprofit. **MCP tool:** `get_fund_summary`"
    ),
)
def get_funding_summary(
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
    fund_id: Annotated[int | None, Query(gt=0)] = None,
) -> FundingSummaryOut:
    validated_input = GetFundSummaryInput(fund_id=fund_id)
    return funding_service.get_funding_summary(current_staff, fund_id=validated_input.fund_id)


@app.post(
    "/requests",
    response_model=dict[str, RequestOut],
    status_code=201,
    tags=["Case Worker — Create Requests"],
    summary="Create assistance request",
    description=(
        "**Case Worker only.** Create a new Pending request using `amount_usd` "
        "(does not reserve funds yet; `idempotency_key` is automatically generated server-side "
        "and duplicates return `409 REQUEST_ALREADY_EXISTS`). "
        "**MCP tool:** `create_request`"
    ),
)
def create_request(
    request_payload: CreateRequestExternalInput,
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
) -> dict[str, RequestOut]:
    created_request = funding_service.create_request(
        current_staff, request_payload.to_internal_input()
    )
    return {"request": created_request}


@app.get(
    "/requests",
    response_model=list[RequestOut],
    tags=["All Staff — Read Requests"],
    summary="List assistance requests",
    description=(
        "All staff roles. List requests in the caller's nonprofit with optional "
        "`status`, `fund_id`, or `participant_id` filters. **MCP tool:** `list_requests`"
    ),
)
def list_requests(
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
    status: RequestStatus | None = None,
    fund_id: Annotated[int | None, Query(gt=0)] = None,
    participant_id: Annotated[int | None, Query(gt=0)] = None,
) -> list[RequestOut]:
    return funding_service.list_requests(
        current_staff,
        ListRequestsInput(
            status=status,
            fund_id=fund_id,
            participant_id=participant_id,
        ),
    )


@app.get(
    "/requests/{request_id}",
    tags=["All Staff — Read Requests"],
    summary="Get assistance request details",
    description=(
        "All staff roles. Get details for a specific request and its payment record (if paid) "
        "in the caller's nonprofit. **MCP tool:** `get_request`"
    ),
)
def get_request(
    request_id: int,
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
) -> dict[str, RequestOut | PaymentOut | None]:
    assistance_request, payment_record = funding_service.get_request(
        current_staff, GetRequestInput(request_id=request_id)
    )
    return {"request": assistance_request, "payment": payment_record}


@app.post(
    "/requests/{request_id}/approve",
    tags=["Program Manager — Approve & Reject"],
    summary="Approve assistance request",
    description=(
        "**Program Manager only.** Atomically reserve the full amount and approve a Pending "
        "request (idempotent if already Approved). **MCP tool:** `approve_request`"
    ),
)
def approve_request(
    request_id: int,
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
) -> dict[str, RequestOut | FundSummaryOut]:
    approved_request, updated_fund_summary = funding_service.approve_request(
        current_staff, ApproveRequestInput(request_id=request_id)
    )
    return {"request": approved_request, "fund_summary": updated_fund_summary}


@app.post(
    "/requests/{request_id}/reject",
    tags=["Program Manager — Approve & Reject"],
    summary="Reject assistance request",
    description=(
        "**Program Manager only.** Reject a Pending request without changing fund balances. "
        "**MCP tool:** `reject_request`"
    ),
)
def reject_request(
    request_id: int,
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
    reject_body: Annotated[RejectBody | None, Body()] = None,
) -> dict[str, RequestOut]:
    rejected_request = funding_service.reject_request(
        current_staff,
        RejectRequestInput(
            request_id=request_id,
            reason=reject_body.reason if reject_body else None,
        ),
    )
    return {"request": rejected_request}


@app.post(
    "/requests/{request_id}/pay",
    tags=["Finance Staff — Payments"],
    summary="Record payment for approved request",
    description=(
        "**Finance Staff only.** Record a simulated full-amount payment once for an Approved "
        "request (`committed` → `paid`; available balance does not drop again). "
        "**MCP tool:** `record_payment`"
    ),
)
def record_payment(
    request_id: int,
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
    payment_body: Annotated[PaymentBody | None, Body()] = None,
) -> dict[str, RequestOut | PaymentOut | FundSummaryOut]:
    paid_request, recorded_payment, updated_fund_summary = funding_service.record_payment(
        current_staff,
        RecordPaymentInput(
            request_id=request_id,
            reference_code=payment_body.reference_code if payment_body else None,
        ),
    )
    return {
        "request": paid_request,
        "payment": recorded_payment,
        "fund_summary": updated_fund_summary,
    }


@app.get(
    "/audit-events",
    response_model=list[AuditEventOut],
    tags=["All Staff — Audit History"],
    summary="List audit events",
    description=(
        "All staff roles. List immutable append-only audit events in the caller's nonprofit "
        "with optional `request_id` and `action` filters. **MCP tool:** `list_audit_events`"
    ),
)
def list_audit_events(
    current_staff: Annotated[AuthenticatedStaff, Depends(get_current_staff)],
    funding_service: Annotated[FundingService, Depends(get_funding_service)],
    request_id: Annotated[int | None, Query(gt=0)] = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditEventOut]:
    return funding_service.list_audit_events(
        current_staff,
        ListAuditEventsInput(request_id=request_id, action=action, limit=limit),
    )
