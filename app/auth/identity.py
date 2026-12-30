"""Server-side resolution of trusted fixture identities and role guards."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.auth.errors import (
    ForbiddenRoleError,
    IdentityMissingError,
    IdentityUnknownError,
)
from app.config import configure_logging
from app.models import StaffRole
from app.repositories.staff import StaffRepository

logger = configure_logging()


@dataclass(frozen=True, slots=True)
class AuthenticatedStaff:
    """Verified caller identity resolved strictly on the server."""

    staff_id: int
    staff_code: str
    name: str
    email: str
    role: StaffRole
    nonprofit_id: int
    nonprofit_name: str


def resolve_staff_identity(db_session: Session, raw_staff_code: str | None) -> AuthenticatedStaff:
    """Resolve ``raw_staff_code`` (e.g. ``case_worker_1``) strictly via StaffRepository.

    Role and nonprofit membership are read exclusively from the database — never
    parsed from or granted by the header string itself.
    """
    cleaned_staff_code = (raw_staff_code or "").strip()
    if not cleaned_staff_code:
        logger.warning("auth_denied reason=identity_missing")
        raise IdentityMissingError(
            "Caller identity is missing. Configure the STAFF_ID environment variable "
            "or pass X-Staff-Id on HTTP requests (e.g. 'case_worker_1')."
        )

    staff_and_nonprofit = StaffRepository(db_session).get_staff_with_nonprofit(cleaned_staff_code)
    if staff_and_nonprofit is None:
        logger.warning("auth_denied reason=identity_unknown staff_code=%s", cleaned_staff_code)
        raise IdentityUnknownError(
            f"Unknown staff identity: {cleaned_staff_code!r}.",
            details={"staff_code": cleaned_staff_code},
        )

    staff_record, nonprofit_record = staff_and_nonprofit
    return AuthenticatedStaff(
        staff_id=staff_record.id,
        staff_code=staff_record.staff_code,
        name=staff_record.name,
        email=staff_record.email,
        role=StaffRole(staff_record.role),
        nonprofit_id=nonprofit_record.id,
        nonprofit_name=nonprofit_record.name,
    )


def require_roles(current_staff: AuthenticatedStaff, *allowed_roles: StaffRole) -> None:
    """Ensure the authenticated staff member holds one of ``allowed_roles``."""
    if current_staff.role not in allowed_roles:
        allowed_role_names = [allowed_role.value for allowed_role in allowed_roles]
        logger.warning(
            "rbac_denied staff_id=%s nonprofit_id=%s role=%s required=%s",
            current_staff.staff_id,
            current_staff.nonprofit_id,
            current_staff.role.value,
            allowed_role_names,
        )
        raise ForbiddenRoleError(
            f"Role '{current_staff.role.value}' is not permitted to perform this action. "
            f"Required role(s): {', '.join(allowed_role_names)}.",
            details={
                "role": current_staff.role.value,
                "required_roles": allowed_role_names,
            },
        )
