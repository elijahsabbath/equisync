"""Request and response schemas for FastAPI endpoints."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from models.schema import (
    AmortizationStrategy,
    AuditReport,
    DeliveryResult,
    EmployeeCompensation,
)


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    employee_count: int
    reporting_currency: str
    database_url: str


class ConnectorInfo(BaseModel):
    id: str
    class_name: str
    status: str
    description: str
    supports_import: bool
    supports_alert_push: bool


class JSONImportRequest(BaseModel):
    source: str = Field(default="rest_json", description="Identifier for the source HRIS/system.")
    employees: List[EmployeeCompensation] = Field(..., min_length=1)


class AuditRequest(BaseModel):
    employees: Optional[List[EmployeeCompensation]] = Field(
        default=None,
        description="Optional inline employee list; defaults to persisted SQLite records when omitted.",
    )
    push_alerts: bool = Field(
        default=False,
        description="When true, sends flagged alerts via outbound webhook (or dry-run if URL unset).",
    )
    webhook_url: Optional[str] = Field(
        default=None,
        description="Override outbound webhook URL for this audit run.",
    )
    dry_run_webhook: bool = Field(
        default=True,
        description="When true, prepares webhook payload without making an external HTTP call.",
    )
    persist_snapshot: bool = Field(default=True)


class AuditAPIResponse(BaseModel):
    report: AuditReport
    snapshot_id: Optional[int] = None
    alert_delivery: Optional[DeliveryResult] = None


class SimulateRaiseRequest(BaseModel):
    employee_id: str = Field(..., min_length=1)
    proposed_base_pay: Optional[float] = Field(default=None, gt=0)
    raise_amount: Optional[float] = Field(default=None)
    raise_percent: Optional[float] = Field(default=None, gt=-99.0, lt=500.0)
    employees: Optional[List[EmployeeCompensation]] = Field(
        default=None,
        description="Optional inline dataset override; defaults to DB employees.",
    )


class BudgetPlanRequest(BaseModel):
    quarters: Literal[1, 2, 4] = Field(default=4)
    strategy: AmortizationStrategy = Field(default="risk_prioritized")
    department: Optional[str] = Field(default=None)
    min_severity: Optional[Literal["warning", "critical"]] = Field(default=None)
    min_risk_score: float = Field(default=0.0, ge=0.0, le=100.0)
    employees: Optional[List[EmployeeCompensation]] = Field(default=None)
