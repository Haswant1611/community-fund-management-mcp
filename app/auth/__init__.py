"""Authentication, identity resolution, and role-based authorization."""

from app.auth.errors import (
    AppError,
    AuthConfigError,
    ForbiddenRoleError,
    IdempotencyConflictError,
    IdentityMissingError,
    IdentityUnknownError,
    InsufficientFundsError,
    InvalidStateTransitionError,
    InvalidTokenError,
    NotFoundError,
    PaymentAlreadyRecordedError,
    ValidationDomainError,
)
from app.auth.identity import (
    AuthenticatedStaff,
    require_roles,
    resolve_staff_identity,
)

__all__ = [
    "AppError",
    "AuthConfigError",
    "AuthenticatedStaff",
    "ForbiddenRoleError",
    "IdempotencyConflictError",
    "IdentityMissingError",
    "IdentityUnknownError",
    "InsufficientFundsError",
    "InvalidStateTransitionError",
    "InvalidTokenError",
    "NotFoundError",
    "PaymentAlreadyRecordedError",
    "ValidationDomainError",
    "require_roles",
    "resolve_staff_identity",
]
