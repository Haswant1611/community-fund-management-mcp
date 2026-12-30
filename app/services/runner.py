"""Service-layer execution helper keeping MCP tools free of direct database access."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from app.auth.identity import AuthenticatedStaff, resolve_staff_identity
from app.database.session import SessionLocal
from app.services.funding_service import FundingService


def execute_as_staff[ResultType](
    staff_code: str | None,
    operation: Callable[[FundingService, AuthenticatedStaff], ResultType],
    *,
    session_factory: Callable[[], Session] = SessionLocal,
) -> ResultType:
    """Open a DB session, resolve caller identity, and run ``operation`` via FundingService."""
    with session_factory() as db_session:
        current_staff = resolve_staff_identity(db_session, staff_code)
        funding_service = FundingService(db_session)
        return operation(funding_service, current_staff)
