"""Orchestrator combining equity evaluation, flight risk, and KPI aggregation."""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Sequence

from engine.equity import compute_equity_health_score, evaluate_equity
from engine.flight_risk import estimate_flight_risk, estimate_turnover_cost
from models.config import Settings
from models.schema import (
    AuditAlert,
    AuditReport,
    AuditSummary,
    DepartmentMetrics,
    EmployeeAuditRecord,
    EmployeeCompensation,
)


def run_audit(employees: Sequence[EmployeeCompensation], settings: Settings) -> AuditReport:
    """Run a complete EquiSync pay-equity audit over canonical employee records."""
    evaluated, band_metrics, band_stats = evaluate_equity(employees, settings)
    score_breakdown = compute_equity_health_score(evaluated, band_stats, settings)

    records: List[EmployeeAuditRecord] = []
    alerts: List[AuditAlert] = []
    by_department: Dict[str, List[tuple]] = defaultdict(list)

    for item in evaluated:
        risk_score, risk_tier, risk_factors, attrition_prob = estimate_flight_risk(
            compa_ratio=item.compa_ratio,
            performance_rating=item.employee.performance_rating,
            tenure_months=item.employee.tenure_months,
            is_bottom_quartile=item.is_bottom_quartile,
        )
        turnover_cost, expected_loss = estimate_turnover_cost(
            normalized_base_pay=item.normalized_base_pay,
            level=item.employee.level,
            annual_attrition_probability=attrition_prob,
            settings=settings,
        )
        roi_ratio = round(expected_loss / item.remediation_gap, 2) if item.remediation_gap > 0 else 0.0

        rec = EmployeeAuditRecord(
            employee_id=item.employee.employee_id,
            department=item.employee.department,
            role=item.employee.role,
            level=item.employee.level,
            original_currency=item.employee.currency,
            reporting_currency=settings.reporting_currency,
            base_pay=round(item.employee.base_pay, 2),
            normalized_base_pay=item.normalized_base_pay,
            band_key=item.band_key,
            band_midpoint=item.band_midpoint,
            band_size=item.band_size,
            compa_ratio=item.compa_ratio,
            compa_ratio_source=item.compa_ratio_source,
            performance_rating=item.employee.performance_rating,
            tenure_months=item.employee.tenure_months,
            z_score=item.z_score,
            severity=item.severity,
            flag_reasons=item.flag_reasons,
            target_base_pay=item.target_base_pay,
            remediation_gap=item.remediation_gap,
            flight_risk_score=risk_score,
            flight_risk_tier=risk_tier,
            flight_risk_factors=risk_factors,
            annual_attrition_probability=attrition_prob,
            estimated_turnover_cost=turnover_cost,
            expected_attrition_loss=expected_loss,
            turnover_roi_ratio=roi_ratio,
        )
        records.append(rec)
        by_department[item.employee.department].append((item, rec))

        if item.severity != "healthy":
            alerts.append(
                AuditAlert(
                    employee_id=rec.employee_id,
                    department=rec.department,
                    role=rec.role,
                    level=rec.level,
                    severity=item.severity,
                    flag_reasons=rec.flag_reasons,
                    current_base_pay=rec.base_pay,
                    normalized_base_pay=rec.normalized_base_pay,
                    compa_ratio=rec.compa_ratio,
                    target_base_pay=rec.target_base_pay,
                    remediation_gap=rec.remediation_gap,
                    flight_risk_score=rec.flight_risk_score,
                    flight_risk_tier=rec.flight_risk_tier,
                    estimated_turnover_cost=rec.estimated_turnover_cost,
                    expected_attrition_loss=rec.expected_attrition_loss,
                    currency=settings.reporting_currency,
                )
            )

    # Sort alerts with highest urgency first
    severity_rank = {"critical": 0, "warning": 1, "overpaid": 2}
    alerts.sort(key=lambda a: (severity_rank[a.severity], -a.flight_risk_score, -a.remediation_gap))

    departments: List[DepartmentMetrics] = []
    for dept_name, pairs in sorted(by_department.items()):
        dept_evals = [p[0] for p in pairs]
        dept_recs = [p[1] for p in pairs]
        dept_score = compute_equity_health_score(dept_evals, band_stats, settings)
        compas = [r.compa_ratio for r in dept_recs]
        flagged = [r for r in dept_recs if r.severity != "healthy"]
        underpaid = [r for r in dept_recs if r.severity in ("warning", "critical")]
        overpaid = [r for r in dept_recs if r.severity == "overpaid"]

        departments.append(
            DepartmentMetrics(
                department=dept_name,
                headcount=len(dept_recs),
                avg_compa_ratio=round(statistics.fmean(compas), 4),
                min_compa_ratio=round(min(compas), 4),
                max_compa_ratio=round(max(compas), 4),
                equity_health_score=dept_score.overall_score,
                flagged_count=len(flagged),
                underpaid_count=len(underpaid),
                overpaid_count=len(overpaid),
                remediation_total=round(sum(r.remediation_gap for r in underpaid), 2),
                turnover_exposure_total=round(sum(r.estimated_turnover_cost for r in flagged), 2),
                expected_loss_total=round(sum(r.expected_attrition_loss for r in flagged), 2),
                avg_flight_risk=round(statistics.fmean(r.flight_risk_score for r in dept_recs), 1),
                currency=settings.reporting_currency,
            )
        )

    total_payroll = round(sum(r.normalized_base_pay for r in records), 2)
    flagged_recs = [r for r in records if r.severity != "healthy"]
    critical_count = sum(1 for r in records if r.severity == "critical")
    warning_count = sum(1 for r in records if r.severity == "warning")
    overpaid_count = sum(1 for r in records if r.severity == "overpaid")
    inversion_count = sum(1 for item in evaluated if item.is_performance_inversion)
    high_risk_count = sum(1 for r in records if r.flight_risk_tier in ("high", "critical"))
    total_remediation = round(sum(r.remediation_gap for r in records), 2)
    total_turnover = round(sum(r.estimated_turnover_cost for r in flagged_recs), 2)
    total_expected_loss = round(sum(r.expected_attrition_loss for r in flagged_recs), 2)

    summary = AuditSummary(
        total_employees=len(records),
        total_payroll=total_payroll,
        reporting_currency=settings.reporting_currency,
        equity_health_score=score_breakdown.overall_score,
        equity_grade=score_breakdown.grade,
        score_breakdown=score_breakdown,
        flagged_count=len(flagged_recs),
        critical_count=critical_count,
        warning_count=warning_count,
        overpaid_count=overpaid_count,
        performance_inversion_count=inversion_count,
        high_flight_risk_count=high_risk_count,
        total_remediation_cost=total_remediation,
        remediation_pct_of_payroll=round((total_remediation / total_payroll) * 100.0, 2) if total_payroll > 0 else 0.0,
        total_turnover_exposure=total_turnover,
        total_expected_attrition_loss=total_expected_loss,
        avg_compa_ratio=round(statistics.fmean(r.compa_ratio for r in records), 4) if records else 0.0,
        avg_flight_risk=round(statistics.fmean(r.flight_risk_score for r in records), 1) if records else 0.0,
    )

    return AuditReport(
        generated_at=datetime.now(timezone.utc),
        summary=summary,
        departments=departments,
        bands=band_metrics,
        employees=records,
        alerts=alerts,
    )
