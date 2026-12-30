"""Tests for opt-in OAuth 2.1 / OIDC Bearer JWT verification (AUTH_MODE=jwt)."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database.seed import seed_database
from app.database.session import create_db_engine, reset_db_globals
from app.main import app

TEST_JWT_SECRET = "unit-test-super-secret-signing-key-32bytes"
TEST_ISSUER = "https://auth.communitybridge.example"
TEST_AUDIENCE = "community-bridge-api"


def _make_token(
    *,
    subject: str,
    secret: str = TEST_JWT_SECRET,
    issuer: str = TEST_ISSUER,
    audience: str = TEST_AUDIENCE,
    expires_delta: timedelta = timedelta(minutes=15),
    extra_claims: dict[str, object] | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, object] = {
        "sub": subject,
        "iss": issuer,
        "aud": audience,
        "iat": now,
        "exp": now + expires_delta,
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture()
def jwt_client(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    monkeypatch.setenv("AUTH_MODE", "jwt")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("JWT_ISSUER", TEST_ISSUER)
    monkeypatch.setenv("JWT_AUDIENCE", TEST_AUDIENCE)
    get_settings.cache_clear()
    reset_db_globals()

    engine = create_db_engine(test_database_url)
    seed_database(engine, reset=True)
    engine.dispose()

    with TestClient(app) as client:
        yield client

    reset_db_globals()
    get_settings.cache_clear()


def test_jwt_valid_token_maps_server_side_role_and_ignores_forged_claims(
    jwt_client: TestClient,
) -> None:
    token = _make_token(
        subject="case_worker_1",
        # Forged role/nonprofit claims MUST be ignored; server DB is authoritative.
        extra_claims={"role": "program_manager", "nonprofit_id": 2},
    )
    response = jwt_client.get("/whoami", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    identity = response.json()
    assert identity["staff_id"] == 1
    assert identity["staff_code"] == "case_worker_1"
    assert identity["role"] == "case_worker"
    assert identity["nonprofit_id"] == 1


def test_jwt_missing_malformed_expired_and_invalid_tokens_rejected(
    jwt_client: TestClient,
) -> None:
    # Missing Authorization header
    missing = jwt_client.get("/whoami")
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "INVALID_TOKEN"

    # Malformed header (not Bearer)
    malformed = jwt_client.get("/whoami", headers={"Authorization": "Basic abc123"})
    assert malformed.status_code == 401
    assert malformed.json()["error"]["code"] == "INVALID_TOKEN"

    # Expired token
    expired_token = _make_token(subject="case_worker_1", expires_delta=timedelta(minutes=-5))
    expired = jwt_client.get("/whoami", headers={"Authorization": f"Bearer {expired_token}"})
    assert expired.status_code == 401
    assert expired.json()["error"]["code"] == "INVALID_TOKEN"

    # Wrong signature
    bad_sig_token = _make_token(
        subject="case_worker_1", secret="wrong-signing-key-that-is-32bytes!"
    )
    bad_sig = jwt_client.get("/whoami", headers={"Authorization": f"Bearer {bad_sig_token}"})
    assert bad_sig.status_code == 401
    assert bad_sig.json()["error"]["code"] == "INVALID_TOKEN"

    # Wrong audience
    bad_aud_token = _make_token(subject="case_worker_1", audience="other-service")
    bad_aud = jwt_client.get("/whoami", headers={"Authorization": f"Bearer {bad_aud_token}"})
    assert bad_aud.status_code == 401
    assert bad_aud.json()["error"]["code"] == "INVALID_TOKEN"

    # Valid token, unknown staff subject
    unknown_token = _make_token(subject="program_manager_999")
    unknown = jwt_client.get("/whoami", headers={"Authorization": f"Bearer {unknown_token}"})
    assert unknown.status_code == 401
    assert unknown.json()["error"]["code"] == "IDENTITY_UNKNOWN"
