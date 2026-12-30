"""Typed domain/auth exceptions with stable error codes for MCP and HTTP."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base application error carrying a stable code and HTTP status."""

    code: str = "INTERNAL_ERROR"
    http_status: int = 500

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        return {
            "success": False,
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
            },
        }


class IdentityMissingError(AppError):
    code = "IDENTITY_MISSING"
    http_status = 401


class IdentityUnknownError(AppError):
    code = "IDENTITY_UNKNOWN"
    http_status = 401


class ForbiddenRoleError(AppError):
    code = "FORBIDDEN_ROLE"
    http_status = 403


class NotFoundError(AppError):
    code = "NOT_FOUND"
    http_status = 404


class ValidationDomainError(AppError):
    code = "VALIDATION_ERROR"
    http_status = 422


class InvalidStateTransitionError(AppError):
    code = "INVALID_STATE_TRANSITION"
    http_status = 409


class InsufficientFundsError(AppError):
    code = "INSUFFICIENT_FUNDS"
    http_status = 409


class PaymentAlreadyRecordedError(AppError):
    code = "PAYMENT_ALREADY_RECORDED"
    http_status = 409


class RequestAlreadyExistsError(AppError):
    code = "REQUEST_ALREADY_EXISTS"
    http_status = 409


class IdempotencyConflictError(AppError):
    code = "IDEMPOTENCY_KEY_CONFLICT"
    http_status = 409


class InvalidTokenError(AppError):
    code = "INVALID_TOKEN"
    http_status = 401


class AuthConfigError(AppError):
    code = "AUTH_CONFIG_ERROR"
    http_status = 500
