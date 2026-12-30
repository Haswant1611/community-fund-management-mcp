"""Shared pytest fixtures backed by a real PostgreSQL test database.

Start PostgreSQL first with:
    docker compose up -d --wait

Reads ``TEST_DATABASE_URL`` (or derives ``<db_name>_test`` from ``DATABASE_URL``)
from the environment or local ``.env`` file — no hardcoded credentials.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database.seed import seed_database
from app.database.session import create_db_engine


def _resolve_test_database_url() -> str:
    settings = get_settings()
    explicit_test_url = (settings.test_database_url or "").strip()
    if explicit_test_url:
        return explicit_test_url

    base_url = settings.database_url.strip()
    if not base_url:
        raise RuntimeError(
            "Set TEST_DATABASE_URL or DATABASE_URL in your environment or .env file."
        )
    parsed = make_url(base_url)
    base_name = parsed.database or "community_bridge"
    return parsed.set(database=f"{base_name}_test").render_as_string(hide_password=False)


def _ensure_postgres_database_exists(database_url: str) -> None:
    parsed_url = make_url(database_url)
    target_db_name = parsed_url.database
    if not target_db_name:
        return
    admin_url = parsed_url.set(database="postgres")
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", future=True)
    try:
        with admin_engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :db_name"),
                {"db_name": target_db_name},
            ).scalar()
            if not exists:
                connection.execute(text(f'CREATE DATABASE "{target_db_name}"'))
    finally:
        admin_engine.dispose()


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = _resolve_test_database_url()
    _ensure_postgres_database_exists(url)
    return url


@pytest.fixture()
def test_engine(test_database_url: str) -> Generator[Engine, None, None]:
    engine = create_db_engine(test_database_url)
    seed_database(engine, reset=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def session_factory(test_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
