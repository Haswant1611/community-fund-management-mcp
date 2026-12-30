"""Opt-in OAuth 2.1 / OIDC Bearer JWT verification mapped to server-side staff records.

Important security rule:
Even when JWT authentication is enabled (``AUTH_MODE=jwt``), authorization roles
and nonprofit membership are resolved **exclusively** from the server-side
``staff`` database table using the verified ``sub`` claim—any ``role`` or
``nonprofit_id`` claims present inside the token payload are ignored.
"""

from __future__ import annotations

from typing import Any

import jwt
from jwt import InvalidTokenError as PyJWTError
from sqlalchemy.orm import Session

from app.auth.errors import AuthConfigError, InvalidTokenError
from app.auth.identity import AuthenticatedStaff, resolve_staff_identity
from app.config import Settings, configure_logging

logger = configure_logging()


def _extract_bearer_token(authorization_header: str | None) -> str:
    if not authorization_header or not authorization_header.strip():
        raise InvalidTokenError(
            "Missing Authorization header. Provide 'Authorization: Bearer <jwt>'."
        )
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise InvalidTokenError("Malformed Authorization header. Expected 'Bearer <jwt>'.")
    return parts[1].strip()


def _resolve_verification_key(settings: Settings) -> str:
    algorithm = settings.jwt_algorithm.upper()
    if algorithm.startswith("HS"):
        if not settings.jwt_secret:
            raise AuthConfigError(
                "JWT_SECRET must be configured when AUTH_MODE=jwt with HMAC algorithms."
            )
        return settings.jwt_secret
    if not settings.jwt_public_key:
        raise AuthConfigError(
            "JWT_PUBLIC_KEY must be configured when AUTH_MODE=jwt with asymmetric algorithms."
        )
    return settings.jwt_public_key


def resolve_jwt_identity(
    db_session: Session,
    authorization_header: str | None,
    settings: Settings,
) -> AuthenticatedStaff:
    """Validate Bearer JWT (signature, exp, optional iss/aud) and resolve ``sub`` to staff."""
    raw_token = _extract_bearer_token(authorization_header)
    verification_key = _resolve_verification_key(settings)

    decode_options: dict[str, Any] = {"require": ["sub", "exp"]}
    decode_kwargs: dict[str, object] = {
        "algorithms": [settings.jwt_algorithm],
        "options": decode_options,
    }
    if settings.jwt_issuer:
        decode_kwargs["issuer"] = settings.jwt_issuer
    if settings.jwt_audience:
        decode_kwargs["audience"] = settings.jwt_audience

    try:
        verified_claims = jwt.decode(
            raw_token,
            verification_key,
            **decode_kwargs,  # type: ignore[arg-type]
        )
    except PyJWTError as jwt_error:
        logger.warning("jwt_validation_failed reason=%s", jwt_error)
        raise InvalidTokenError(
            "Invalid or expired Bearer token.",
            details={"reason": str(jwt_error)},
        ) from jwt_error

    subject_staff_id = str(verified_claims.get("sub", "")).strip()
    if not subject_staff_id:
        raise InvalidTokenError("JWT token is missing a valid 'sub' claim.")

    # Resolve role and nonprofit strictly from the database (ignore token role claims).
    return resolve_staff_identity(db_session, subject_staff_id)
