"""Centralized error translation shared by FastAPI middleware and MCP tools.

Guarantees every error—domain, auth, validation, HTTP routing, or unexpected
runtime failure—is converted into one consistent, safe JSON structure without
leaking internal stack traces or database details to callers.
"""

from __future__ import annotations

from typing import Any

from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth.errors import AppError
from app.config import configure_logging

logger = configure_logging()

HTTP_STATUS_ERROR_CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
}


def build_error_payload(
    error_code: str,
    error_message: str,
    *,
    error_details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the canonical JSON error envelope used by HTTP and MCP."""
    return {
        "success": False,
        "error": {
            "code": error_code,
            "message": error_message,
            "details": error_details or {},
        },
    }


def _clean_validation_message(raw_message: str) -> str:
    return raw_message.removeprefix("Value error, ").strip()


def _format_validation_errors(
    validation_error: ValidationError | RequestValidationError,
) -> list[dict[str, Any]]:
    return [
        {
            "loc": list(field_error["loc"]),
            "msg": _clean_validation_message(field_error["msg"]),
            "type": field_error["type"],
        }
        for field_error in validation_error.errors()
    ]


def translate_exception(
    raised_error: BaseException,
    *,
    source_context: str = "",
) -> tuple[int, dict[str, Any]]:
    """Map any exception to ``(http_status_code, canonical_error_payload)``."""
    if isinstance(raised_error, AppError):
        return raised_error.http_status, raised_error.to_payload()

    if isinstance(raised_error, (ValidationError, RequestValidationError)):
        formatted_errors = _format_validation_errors(raised_error)
        if len(formatted_errors) == 1 and formatted_errors[0]["msg"]:
            validation_message = formatted_errors[0]["msg"]
        elif formatted_errors:
            validation_message = "; ".join(
                error["msg"] for error in formatted_errors if error["msg"]
            )
        else:
            validation_message = "Invalid request payload or parameters."
        return 422, build_error_payload(
            "VALIDATION_ERROR",
            validation_message,
            error_details={"errors": formatted_errors},
        )

    if isinstance(raised_error, StarletteHTTPException):
        error_code = HTTP_STATUS_ERROR_CODES.get(raised_error.status_code, "HTTP_ERROR")
        error_message = (
            str(raised_error.detail)
            if raised_error.detail
            else "The HTTP request could not be completed."
        )
        return raised_error.status_code, build_error_payload(
            error_code,
            error_message,
        )

    logger.exception(
        "unhandled_error context=%s error_type=%s error=%s",
        source_context or "unknown",
        type(raised_error).__name__,
        raised_error,
    )
    return 500, build_error_payload(
        "INTERNAL_ERROR",
        "An unexpected internal error occurred.",
    )
