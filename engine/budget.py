"""CFO Budget Amortization — split remediation spend across 1, 2, or 4 quarters."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from models.schema import (
    AmortizationStrategy,
    AuditReport,
    BudgetPlanResult,
    EmployeeAuditRecord,
    QuarterAllocation,
)


def _cash_weight_for_quarter(quarter_index: int, total_quarters: int) -> float:
    """Fraction of Year 1 payroll impacted when a raise takes effect at start of quarter q."""
    # Example (4 quarters): Q1=1.00, Q2=0.75, Q3=0.50, Q4=0.25
    # Example (2 quarters): H1/Q1=1.00, Q2=0.50
    # Example (1 quarter):  Q1=1.00
    remaining = total_quarters - (quarter_index - 1)
    return remaining / float(total_quarters)


def build_budget_plan(
    report: AuditReport,
    quarters: Literal[1, 2, 4] = 4,
    strategy: AmortizationStrategy = "risk_prioritized",
    department: Optional[str] = None,
    min_severity: Optional[Literal["warning", "critical"]] = None,
    min_risk_score: float = 0.0,
) -> BudgetPlanResult:
    """Split total remediation spend across 1, 2, or 4 quarters."""
    if quarters not in (1, 2, 4):
        raise ValueError("quarters must be 1, 2, or 4.")

    candidates: List[EmployeeAuditRecord] = [
        rec
        for rec in report.employees
        if rec.severity in ("warning", "critical") and rec.remediation_gap > 0
    ]

    if department:
        dept_lower = department.strip().lower()
        candidates = [c for c in candidates if c.department.lower() == dept_lower]
    if min_severity == "critical":
        candidates = [c for c in candidates if c.severity == "critical"]
    if min_risk_score > 0:
        candidates = [c for c in candidates if c.flight_risk_score >= min_risk_score]

    filters_applied: Dict[str, Any] = {
        "department": department,
        "min_severity": min_severity,
        "min_risk_score": min_risk_score,
    }

    total_remediation = round(sum(c.remediation_gap for c in candidates), 2)
    total_turnover = round(sum(c.estimated_turnover_cost for c in candidates), 2)
    total_expected_loss = round(sum(c.expected_attrition_loss for c in candidates), 2)

    if not candidates:
        empty_schedule = [
            QuarterAllocation(
                quarter=f"Q{q}",
                quarter_index=q,
                employees_count=0,
                employee_ids=[],
                annualized_raise_added=0.0,
                quarter_cash_impact=0.0,
                cumulative_annualized_run_rate=0.0,
                cumulative_cash_impact_year1=0.0,
                expected_loss_addressed=0.0,
                turnover_exposure_addressed=0.0,
                cumulative_risk_reduction_pct=100.0,
            )
            for q in range(1, quarters + 1)
        ]
        return BudgetPlanResult(
            quarters=quarters,
            strategy=strategy,
            reporting_currency=report.summary.reporting_currency,
            total_candidates=0,
            total_annualized_remediation=0.0,
            year1_total_cash_impact=0.0,
            total_turnover_exposure_addressed=0.0,
            total_expected_loss_avoided=0.0,
            net_expected_savings_year1=0.0,
            roi_multiple=0.0,
            filters_applied=filters_applied,
            schedule=empty_schedule,
        )

    buckets: List[List[EmployeeAuditRecord]] = [[] for _ in range(quarters)]

    if strategy == "risk_prioritized":
        # Address highest flight-risk / ROI employees first
        ordered = sorted(
            candidates,
            key=lambda c: (-c.flight_risk_score, -c.turnover_roi_ratio, -c.remediation_gap),
        )
        target_per_q = total_remediation / float(quarters)
        bucket_idx = 0
        running_bucket_cost = 0.0
        for emp in ordered:
            # Move to next bucket when current bucket hits its target budget share
            if (
                bucket_idx < quarters - 1
                and buckets[bucket_idx]
                and running_bucket_cost >= target_per_q
            ):
                bucket_idx += 1
                running_bucket_cost = 0.0
            buckets[bucket_idx].append(emp)
            running_bucket_cost += emp.remediation_gap
    else:
        # Even (straight-line) dollar phasing across quarters
        ordered = sorted(candidates, key=lambda c: c.employee_id)
        for idx, emp in enumerate(ordered):
            buckets[idx % quarters].append(emp)

    schedule: List[QuarterAllocation] = []
    cum_run_rate = 0.0
    cum_cash = 0.0
    cum_loss_addressed = 0.0

    for q_idx in range(1, quarters + 1):
        bucket = buckets[q_idx - 1]
        if strategy == "even":
            # Straight-line equal budget tranche per quarter
            annualized_added = round(total_remediation / float(quarters), 2)
        else:
            annualized_added = round(sum(e.remediation_gap for e in bucket), 2)

        cash_weight = _cash_weight_for_quarter(q_idx, quarters)
        q_cash = round(annualized_added * cash_weight, 2)
        q_loss = round(sum(e.expected_attrition_loss for e in bucket), 2)
        q_turnover = round(sum(e.estimated_turnover_cost for e in bucket), 2)

        cum_run_rate = round(cum_run_rate + annualized_added, 2)
        cum_cash = round(cum_cash + q_cash, 2)
        cum_loss_addressed = round(cum_loss_addressed + q_loss, 2)
        cum_risk_pct = (
            round((cum_loss_addressed / total_expected_loss) * 100.0, 1)
            if total_expected_loss > 0
            else 100.0
        )

        schedule.append(
            QuarterAllocation(
                quarter=f"Q{q_idx}",
                quarter_index=q_idx,
                employees_count=len(bucket),
                employee_ids=[e.employee_id for e in bucket],
                annualized_raise_added=annualized_added,
                quarter_cash_impact=q_cash,
                cumulative_annualized_run_rate=cum_run_rate,
                cumulative_cash_impact_year1=cum_cash,
                expected_loss_addressed=q_loss,
                turnover_exposure_addressed=q_turnover,
                cumulative_risk_reduction_pct=min(100.0, cum_risk_pct),
            )
        )

    # Correct penny rounding on even strategy so sum matches total_remediation exactly
    if strategy == "even" and schedule:
        diff = round(total_remediation - sum(s.annualized_raise_added for s in schedule), 2)
        if abs(diff) > 0:
            last = schedule[-1]
            last.annualized_raise_added = round(last.annualized_raise_added + diff, 2)
            last.quarter_cash_impact = round(
                last.quarter_cash_impact + diff * _cash_weight_for_quarter(quarters, quarters), 2
            )
            last.cumulative_annualized_run_rate = total_remediation
            last.cumulative_cash_impact_year1 = round(sum(s.quarter_cash_impact for s in schedule), 2)

    year1_cash = round(sum(s.quarter_cash_impact for s in schedule), 2)
    net_savings = round(total_expected_loss - year1_cash, 2)
    roi_multiple = round(total_expected_loss / year1_cash, 2) if year1_cash > 0 else 0.0

    return BudgetPlanResult(
        quarters=quarters,
        strategy=strategy,
        reporting_currency=report.summary.reporting_currency,
        total_candidates=len(candidates),
        total_annualized_remediation=total_remediation,
        year1_total_cash_impact=year1_cash,
        total_turnover_exposure_addressed=total_turnover,
        total_expected_loss_avoided=total_expected_loss,
        net_expected_savings_year1=net_savings,
        roi_multiple=roi_multiple,
        filters_applied=filters_applied,
        schedule=schedule,
    )
