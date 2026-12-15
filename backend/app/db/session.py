"""Database engine, session lifecycle and connectivity helpers.

Sync SQLAlchemy is used deliberately: the workload is request-scoped CRUD plus
background workflow jobs that each own a short-lived session. FastAPI still
serves those requests asynchronously, so a slow database call never blocks the
event loop for long (queries are sub-millisecond here), while keeping the stack
simple to reason about and to test.

Background jobs (agent runs) always open their own session via ``session_scope``
and never share a request session across threads.
"""

from __future__ import annotations

import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import Base  # noqa: F401  (ensures metadata is populated)
from app.schemas.health import ComponentHealth

logger = get_logger(__name__)

_is_sqlite = settings.database_url.startswith("sqlite")
_is_memory_sqlite = settings.database_url in {"sqlite://", "sqlite:///:memory:"}

_connect_args: dict = {}
_pool_class = None
if _is_sqlite:
    _connect_args = {"check_same_thread": False}
    if _is_memory_sqlite:
        # Tests share one in-memory database across threads.
        _pool_class = StaticPool

engine: Engine = create_engine(
    settings.database_url,
    echo=settings.sql_echo,
    future=True,
    pool_pre_ping=True,
    connect_args=_connect_args,
    poolclass=_pool_class,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
    class_=Session,
)


if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        """SQLite ignores foreign keys unless the pragma is enabled per connection."""
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: one session per request, always closed."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Session for background jobs; commits on success, rolls back on error."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_database() -> ComponentHealth:
    started = time.perf_counter()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        latency = (time.perf_counter() - started) * 1000
        return ComponentHealth(status="ok", latency_ms=round(latency, 2))
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("database_health_check_failed", extra={"ctx": {"error": str(exc)}})
        return ComponentHealth(status="down", detail=str(exc)[:200])


def init_db() -> None:
    """Create tables from metadata (development / tests only).

    Production deployments run ``alembic upgrade head`` instead.
    """
    if settings.database_url.startswith("sqlite:///"):
        db_path = settings.database_url.removeprefix("sqlite:///")
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
