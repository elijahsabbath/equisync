"""Shared FastAPI dependencies and repository helpers."""

from __future__ import annotations

from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.config import Settings, get_settings
from models.database import AuditSnapshotORM, EmployeeORM, get_db
from models.schema import AuditReport, EmployeeCompensation


def orm_to_canonical(row: EmployeeORM) -> EmployeeCompensation:
    """Convert an ORM row into a canonical EmployeeCompensation model."""
    return EmployeeCompensation(
        employee_id=row.employee_id,
        department=row.department,
        role=row.role,
        level=row.level,
        base_pay=row.base_pay,
        compa_ratio=row.compa_ratio,
        performance_rating=row.performance_rating,
        tenure_months=row.tenure_months,
        currency=row.currency,
    )


def load_employees(
    db: Session,
    department: Optional[str] = None,
    role: Optional[str] = None,
    level: Optional[str] = None,
) -> List[EmployeeCompensation]:
    """Fetch canonical employee records from SQLite with optional filters."""
    stmt = select(EmployeeORM).order_by(EmployeeORM.employee_id)
    if department:
        stmt = stmt.where(EmployeeORM.department.ilike(department.strip()))
    if role:
        stmt = stmt.where(EmployeeORM.role.ilike(f"%{role.strip()}%"))
    if level:
        stmt = stmt.where(EmployeeORM.level.ilike(level.strip()))
    rows = db.scalars(stmt).all()
    return [orm_to_canonical(row) for row in rows]


def upsert_employees(
    db: Session,
    employees: List[EmployeeCompensation],
    source_system: str,
) -> Tuple[int, int]:
    """Insert or update canonical employees by employee_id. Returns (inserted, updated)."""
    inserted = 0
    updated = 0
    for emp in employees:
        existing = db.get(EmployeeORM, emp.employee_id)
        if existing is None:
            db.add(
                EmployeeORM(
                    employee_id=emp.employee_id,
                    department=emp.department,
                    role=emp.role,
                    level=emp.level,
                    base_pay=emp.base_pay,
                    compa_ratio=emp.compa_ratio,
                    performance_rating=emp.performance_rating,
                    tenure_months=emp.tenure_months,
                    currency=emp.currency,
                    source_system=source_system,
                )
            )
            inserted += 1
        else:
            existing.department = emp.department
            existing.role = emp.role
            existing.level = emp.level
            existing.base_pay = emp.base_pay
            existing.compa_ratio = emp.compa_ratio
            existing.performance_rating = emp.performance_rating
            existing.tenure_months = emp.tenure_months
            existing.currency = emp.currency
            existing.source_system = source_system
            updated += 1
    db.commit()
    return inserted, updated


def save_audit_snapshot(db: Session, report: AuditReport) -> AuditSnapshotORM:
    """Persist an audit report snapshot for audit trail and export."""
    snapshot = AuditSnapshotORM(
        total_employees=report.summary.total_employees,
        equity_health_score=report.summary.equity_health_score,
        flagged_count=report.summary.flagged_count,
        total_remediation_cost=report.summary.total_remediation_cost,
        total_turnover_exposure=report.summary.total_turnover_exposure,
        report_json=report.model_dump_json(),
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return snapshot


__all__ = [
    "Settings",
    "get_settings",
    "get_db",
    "load_employees",
    "upsert_employees",
    "save_audit_snapshot",
]
