from collections.abc import Generator
from typing import Tuple

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    future=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    class_=Session,
)


def get_db() -> Generator[Session, None, None]:
    """Yield a SQLAlchemy database session and close it after the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_health() -> Tuple[bool, bool, str | None]:
    """Verify PostgreSQL connectivity and PostGIS extension availability."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            postgis_row = conn.execute(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'postgis')")
            ).scalar()
            return True, bool(postgis_row), None
    except Exception as exc:  # pragma: no cover - surfaced in health response
        return False, False, str(exc)
