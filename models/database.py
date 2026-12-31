"""SQLAlchemy ORM models and database session management."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Generator

from sqlalchemy import DateTime, Float, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from models.config import get_settings


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative ORM base."""


class EmployeeORM(Base):
    """Canonical employee compensation table."""

    __tablename__ = "employees"

    employee_id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    department: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    level: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    base_pay: Mapped[float] = mapped_column(Float, nullable=False)
    compa_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    performance_rating: Mapped[float] = mapped_column(Float, nullable=False)
    tenure_months: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    source_system: Mapped[str] = mapped_column(String(64), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class AuditSnapshotORM(Base):
    """Persisted snapshot of completed pay-equity audits."""

    __tablename__ = "audit_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    total_employees: Mapped[int] = mapped_column(Integer, nullable=False)
    equity_health_score: Mapped[float] = mapped_column(Float, nullable=False)
    flagged_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_remediation_cost: Mapped[float] = mapped_column(Float, nullable=False)
    total_turnover_exposure: Mapped[float] = mapped_column(Float, nullable=False)
    report_json: Mapped[str] = mapped_column(Text, nullable=False)


def build_engine(database_url: str):
    """Create a SQLAlchemy engine compatible with SQLite and server databases."""
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    return create_engine(database_url, connect_args=connect_args, future=True)


_settings = get_settings()
engine = build_engine(_settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(target_engine=None) -> None:
    """Create database tables if they do not yet exist."""
    Base.metadata.create_all(bind=target_engine or engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
