"""Canonical employee compensation schema and shared analytics models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


SeverityLevel = Literal["healthy", "warning", "critical", "overpaid"]
AlertSeverity = Literal["warning", "critical", "overpaid"]
RiskTier = Literal["low", "medium", "high", "critical"]
AmortizationStrategy = Literal["even", "risk_prioritized"]


class EmployeeCompensation(BaseModel):
    """Canonical employee compensation record shared by all connectors and engine modules."""

    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True)

    employee_id: str = Field(..., min_length=1, description="Unique employee identifier.")
    department: str = Field(..., min_length=1, description="Business department name.")
    role: str = Field(..., min_length=1, description="Job role or title family.")
    level: str = Field(..., min_length=1, description="Compensation level or grade (e.g., L3, L4, M1).")
    base_pay: float = Field(..., gt=0, description="Annualized base salary in employee currency.")
    compa_ratio: Optional[float] = Field(
        default=None,
        gt=0,
        description="Salary relative to band midpoint (1.00 = at midpoint). Auto-derived if omitted.",
    )
    performance_rating: float = Field(
        ...,
        ge=1.0,
        le=5.0,
        description="Most recent performance rating on a 1.0–5.0 scale.",
    )
    tenure_months: int = Field(..., ge=0, description="Total tenure in months.")
    currency: str = Field(
        default="USD",
        min_length=3,
        max_length=3,
        description="ISO 4217 three-letter currency code.",
    )

    @field_validator("currency")
    @classmethod
    def _uppercase_currency(cls, value: str) -> str:
        return value.strip().upper()


class AuditAlert(BaseModel):
    """Actionable pay-equity alert pushed to external systems or exported for review."""

    employee_id: str
    department: str
    role: str
    level: str
    severity: AlertSeverity
    flag_reasons: List[str]
    current_base_pay: float
    normalized_base_pay: float
    compa_ratio: float
    target_base_pay: float
    remediation_gap: float
    flight_risk_score: float
    flight_risk_tier: RiskTier
    estimated_turnover_cost: float
    expected_attrition_loss: float
    currency: str


class DeliveryResult(BaseModel):
    """Outcome of pushing audit alerts through a PayrollConnector."""

    connector: str
    success: bool
    delivered_count: int
    destination: str
    message: str = ""
    details: Dict[str, Any] = Field(default_factory=dict)


class RowValidationError(BaseModel):
    """Row-level import error captured without aborting valid rows."""

    row_number: int
    error: str
    raw_record: Dict[str, Any] = Field(default_factory=dict)


class ImportResult(BaseModel):
    """Summary returned after importing records from any connector."""

    source: str
    total_rows: int
    imported_count: int
    updated_count: int
    inserted_count: int
    failed_count: int
    errors: List[RowValidationError] = Field(default_factory=list)


class EmployeeAuditRecord(BaseModel):
    """Full audit evaluation for a single employee."""

    employee_id: str
    department: str
    role: str
    level: str
    original_currency: str
    reporting_currency: str
    base_pay: float
    normalized_base_pay: float
    band_key: str
    band_midpoint: float
    band_size: int
    compa_ratio: float
    compa_ratio_source: Literal["provided", "derived_band_median"]
    performance_rating: float
    tenure_months: int
    z_score: Optional[float] = None
    severity: SeverityLevel
    flag_reasons: List[str] = Field(default_factory=list)
    target_base_pay: float
    remediation_gap: float
    flight_risk_score: float
    flight_risk_tier: RiskTier
    flight_risk_factors: Dict[str, float] = Field(default_factory=dict)
    annual_attrition_probability: float
    estimated_turnover_cost: float
    expected_attrition_loss: float
    turnover_roi_ratio: float


class BandMetrics(BaseModel):
    """Compensation band statistics for a (role, level) peer group."""

    band_key: str
    role: str
    level: str
    headcount: int
    mean_pay: float
    median_pay: float
    p25_pay: float
    p75_pay: float
    min_pay: float
    max_pay: float
    iqr: float
    spread_ratio: float
    coefficient_of_variation: float
    avg_compa_ratio: float
    flagged_count: int
    underpaid_count: int
    overpaid_count: int
    remediation_total: float
    currency: str


class DepartmentMetrics(BaseModel):
    """Equity metrics aggregated by department."""

    department: str
    headcount: int
    avg_compa_ratio: float
    min_compa_ratio: float
    max_compa_ratio: float
    equity_health_score: float
    flagged_count: int
    underpaid_count: int
    overpaid_count: int
    remediation_total: float
    turnover_exposure_total: float
    expected_loss_total: float
    avg_flight_risk: float
    currency: str


class EquityScoreBreakdown(BaseModel):
    """Transparent breakdown of the composite Equity Health Score (0–100)."""

    overall_score: float
    grade: Literal["A", "B", "C", "D", "F"]
    outlier_health_score: float
    dispersion_health_score: float
    performance_alignment_score: float
    weights: Dict[str, float]


class AuditSummary(BaseModel):
    """High-level KPIs for leadership dashboards."""

    total_employees: int
    total_payroll: float
    reporting_currency: str
    equity_health_score: float
    equity_grade: Literal["A", "B", "C", "D", "F"]
    score_breakdown: EquityScoreBreakdown
    flagged_count: int
    critical_count: int
    warning_count: int
    overpaid_count: int
    performance_inversion_count: int
    high_flight_risk_count: int
    total_remediation_cost: float
    remediation_pct_of_payroll: float
    total_turnover_exposure: float
    total_expected_attrition_loss: float
    avg_compa_ratio: float
    avg_flight_risk: float


class AuditReport(BaseModel):
    """Complete equity audit output produced by engine.auditor.run_audit."""

    generated_at: datetime
    summary: AuditSummary
    departments: List[DepartmentMetrics]
    bands: List[BandMetrics]
    employees: List[EmployeeAuditRecord]
    alerts: List[AuditAlert]


class PeerRippleImpact(BaseModel):
    """How a proposed raise affects a peer in the same role/level band."""

    employee_id: str
    department: str
    old_compa_ratio: float
    new_compa_ratio: float
    compa_ratio_delta: float
    old_severity: SeverityLevel
    new_severity: SeverityLevel
    newly_flagged: bool


class RippleSimulationResult(BaseModel):
    """Before/after impact of a proposed raise without mutating stored data."""

    employee_id: str
    department: str
    role: str
    level: str
    reporting_currency: str
    old_base_pay: float
    new_base_pay: float
    raise_amount: float
    raise_percent: float
    old_compa_ratio: float
    new_compa_ratio: float
    compa_ratio_delta: float
    old_severity: SeverityLevel
    new_severity: SeverityLevel
    old_flight_risk_score: float
    new_flight_risk_score: float
    flight_risk_delta: float
    old_flight_risk_tier: RiskTier
    new_flight_risk_tier: RiskTier
    old_band_median: float
    new_band_median: float
    old_band_spread: float
    new_band_spread: float
    old_department_avg_compa: float
    new_department_avg_compa: float
    department_equity_ratio_delta: float
    old_department_health_score: float
    new_department_health_score: float
    old_company_health_score: float
    new_company_health_score: float
    company_health_score_delta: float
    affected_peers: List[PeerRippleImpact]
    newly_flagged_peers_count: int
    estimated_annual_payroll_impact: float
    expected_loss_reduction: float
    recommendation_notes: List[str]


class QuarterAllocation(BaseModel):
    """Remediation spend and risk reduction scheduled for a single quarter."""

    quarter: str
    quarter_index: int
    employees_count: int
    employee_ids: List[str]
    annualized_raise_added: float
    quarter_cash_impact: float
    cumulative_annualized_run_rate: float
    cumulative_cash_impact_year1: float
    expected_loss_addressed: float
    turnover_exposure_addressed: float
    cumulative_risk_reduction_pct: float


class BudgetPlanResult(BaseModel):
    """CFO budget amortization plan splitting remediation across 1, 2, or 4 quarters."""

    quarters: Literal[1, 2, 4]
    strategy: AmortizationStrategy
    reporting_currency: str
    total_candidates: int
    total_annualized_remediation: float
    year1_total_cash_impact: float
    total_turnover_exposure_addressed: float
    total_expected_loss_avoided: float
    net_expected_savings_year1: float
    roi_multiple: float
    filters_applied: Dict[str, Any] = Field(default_factory=dict)
    schedule: List[QuarterAllocation]
