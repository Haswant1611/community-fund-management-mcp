"""PostgreSQL SQLAlchemy engine, session factory, and ACID transaction helper.

Concurrency control:
Critical writes run inside ``begin_transaction(db_session)`` paired with
PostgreSQL row-level locking (``SELECT ... FOR UPDATE``) on the target
``funds`` and ``assistance_requests`` rows in ``FundingRepository``.
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a pooled SQLAlchemy engine for PostgreSQL."""
    settings = get_settings()
    url = database_url or settings.database_url
    if not url.startswith("postgresql"):
        raise ValueError(f"Only PostgreSQL DATABASE_URL values are supported (got: {url!r}).")
    return create_engine(
        url,
        future=True,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )


def get_engine() -> Engine:
    """Return the lazily initialized global SQLAlchemy engine."""
    global _engine
    if _engine is None:
        _engine = create_db_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the lazily initialized global session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _session_factory


def SessionLocal() -> Session:
    """Convenience factory returning a new SQLAlchemy Session."""
    return get_session_factory()()


def reset_db_globals() -> None:
    """Dispose cached engine/session factory (used by tests and reset CLI)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def init_db(engine: Engine | None = None) -> None:
    """Create PostgreSQL tables if they do not exist."""
    import app.models  # noqa: F401 - ensure all ORM models are registered on Base.metadata

    target_engine = engine or get_engine()
    Base.metadata.create_all(bind=target_engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    db_session = SessionLocal()
    try:
        yield db_session
    finally:
        db_session.close()


@contextmanager
def begin_transaction(db_session: Session) -> Iterator[Session]:
    """Execute a critical write section inside an ACID PostgreSQL transaction.

    Rolls back cleanly if any exception is raised; flushes before commit.
    """
    if db_session.in_transaction():
        db_session.rollback()
    with db_session.begin():
        yield db_session
        db_session.flush()
