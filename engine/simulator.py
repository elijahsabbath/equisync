"""Ripple Effect Simulator — preview raise impacts without mutating stored data."""

from __future__ import annotations

from typing import List, Optional, Sequence

from engine.auditor import run_audit
from models.config import Settings
from models.schema import EmployeeCompensation, PeerRippleImpact, RippleSimulationResult


def simulate_raise(
    employees: Sequence[EmployeeCompensation],
    employee_id: str,
    settings: Settings,
    proposed_base_pay: Optional[float] = None,
    raise_amount: Optional[float] = None,
    raise_percent: Optional[float] = None,
) -> RippleSimulationResult:
    """Simulate a proposed salary adjustment and measure band/department ripple effects.

    Pure function: never mutates the input employee models or list.
    """
    provided_inputs = sum(
        val is not None for val in (proposed_base_pay, raise_amount, raise_percent)
    )
    if provided_inputs != 1:
        raise ValueError(
            "Provide exactly one of proposed_base_pay, raise_amount, or raise_percent."
        )

    target_emp = next((emp for emp in employees if emp.employee_id == employee_id), None)
    if target_emp is None:
        raise KeyError(f"Employee '{employee_id}' not found.")

    before_report = run_audit(employees, settings)
    before_emp = next(r for r in before_report.employees if r.employee_id == employee_id)
    before_band = next(b for b in before_report.bands if b.band_key == before_emp.band_key)
    before_dept = next(d for d in before_report.departments if d.department == before_emp.department)

    if proposed_base_pay is not None:
        new_base_pay = float(proposed_base_pay)
    elif raise_amount is not None:
        new_base_pay = target_emp.base_pay + float(raise_amount)
    else:
        new_base_pay = target_emp.base_pay * (1.0 + float(raise_percent) / 100.0)

    if new_base_pay <= 0:
        raise ValueError("Proposed base pay must be greater than zero.")

    new_base_pay = round(new_base_pay, 2)
    actual_raise_amount = round(new_base_pay - target_emp.base_pay, 2)
    actual_raise_pct = round((actual_raise_amount / target_emp.base_pay) * 100.0, 2)

    # Scale target's compa-ratio against their effective midpoint if one was supplied
    updated_compa: Optional[float]
    if target_emp.compa_ratio is not None and target_emp.base_pay > 0:
        effective_midpoint = target_emp.base_pay / target_emp.compa_ratio
        updated_compa = round(new_base_pay / effective_midpoint, 4)
    else:
        updated_compa = None

    simulated_employees = [
        emp.model_copy(update={"base_pay": new_base_pay, "compa_ratio": updated_compa})
        if emp.employee_id == employee_id
        else emp.model_copy()
        for emp in employees
    ]

    after_report = run_audit(simulated_employees, settings)
    after_emp = next(r for r in after_report.employees if r.employee_id == employee_id)
    after_band = next(b for b in after_report.bands if b.band_key == after_emp.band_key)
    after_dept = next(d for d in after_report.departments if d.department == after_emp.department)

    # Measure peer ripple inside the same role/level band relative to shifting band median
    before_emp_map = {r.employee_id: r for r in before_report.employees}
    after_emp_map = {r.employee_id: r for r in after_report.employees}
    affected_peers: List[PeerRippleImpact] = []
    newly_flagged_count = 0

    for peer in employees:
        if peer.employee_id == employee_id:
            continue
        b_peer = before_emp_map[peer.employee_id]
        a_peer = after_emp_map[peer.employee_id]
        if b_peer.band_key != before_emp.band_key:
            continue

        # Show peer's ratio against band median so ripple is visible even when source CSV had static compa_ratio
        old_rel = round(b_peer.normalized_base_pay / before_band.median_pay, 4) if before_band.median_pay > 0 else b_peer.compa_ratio
        new_rel = round(a_peer.normalized_base_pay / after_band.median_pay, 4) if after_band.median_pay > 0 else a_peer.compa_ratio
        delta_rel = round(new_rel - old_rel, 4)

        old_sev = b_peer.severity
        new_sev = a_peer.severity
        # Detect if peer drops below warning threshold relative to new band median
        newly_flagged = (
            (old_sev == "healthy" and new_sev in ("warning", "critical"))
            or (
                old_rel >= settings.underpaid_warning_compa
                and new_rel < settings.underpaid_warning_compa
            )
        )
        if newly_flagged:
            newly_flagged_count += 1

        affected_peers.append(
            PeerRippleImpact(
                employee_id=peer.employee_id,
                department=peer.department,
                old_compa_ratio=old_rel,
                new_compa_ratio=new_rel,
                compa_ratio_delta=delta_rel,
                old_severity=old_sev,
                new_severity=new_sev,
                newly_flagged=newly_flagged,
            )
        )

    affected_peers.sort(key=lambda p: (not p.newly_flagged, p.compa_ratio_delta))

    notes: List[str] = []
    if after_emp.severity == "healthy" and before_emp.severity in ("warning", "critical"):
        notes.append(f"Resolves {before_emp.severity} underpaid flag for {employee_id}.")
    if after_emp.severity == "overpaid":
        notes.append(
            f"Caution: proposed raise pushes {employee_id} above the {settings.overpaid_warning_compa:.2f} overpaid threshold."
        )
    if newly_flagged_count > 0:
        notes.append(
            f"Ripple alert: {newly_flagged_count} peer(s) in {before_emp.role} ({before_emp.level}) fall below "
            f"{settings.underpaid_warning_compa:.2f} relative to the new band median."
        )
    if after_report.summary.equity_health_score > before_report.summary.equity_health_score:
        notes.append(
            f"Improves company Equity Health Score by "
            f"+{after_report.summary.equity_health_score - before_report.summary.equity_health_score:.1f} pts."
        )
    elif after_report.summary.equity_health_score < before_report.summary.equity_health_score:
        notes.append(
            f"Reduces company Equity Health Score by "
            f"{after_report.summary.equity_health_score - before_report.summary.equity_health_score:.1f} pts."
        )
    if not notes:
        notes.append("Minimal equity ripple detected across band and department peers.")

    payroll_delta = round(after_emp.normalized_base_pay - before_emp.normalized_base_pay, 2)
    loss_reduction = round(before_emp.expected_attrition_loss - after_emp.expected_attrition_loss, 2)

    return RippleSimulationResult(
        employee_id=employee_id,
        department=before_emp.department,
        role=before_emp.role,
        level=before_emp.level,
        reporting_currency=settings.reporting_currency,
        old_base_pay=before_emp.base_pay,
        new_base_pay=after_emp.base_pay,
        raise_amount=actual_raise_amount,
        raise_percent=actual_raise_pct,
        old_compa_ratio=before_emp.compa_ratio,
        new_compa_ratio=after_emp.compa_ratio,
        compa_ratio_delta=round(after_emp.compa_ratio - before_emp.compa_ratio, 4),
        old_severity=before_emp.severity,
        new_severity=after_emp.severity,
        old_flight_risk_score=before_emp.flight_risk_score,
        new_flight_risk_score=after_emp.flight_risk_score,
        flight_risk_delta=round(after_emp.flight_risk_score - before_emp.flight_risk_score, 1),
        old_flight_risk_tier=before_emp.flight_risk_tier,
        new_flight_risk_tier=after_emp.flight_risk_tier,
        old_band_median=before_band.median_pay,
        new_band_median=after_band.median_pay,
        old_band_spread=before_band.spread_ratio,
        new_band_spread=after_band.spread_ratio,
        old_department_avg_compa=before_dept.avg_compa_ratio,
        new_department_avg_compa=after_dept.avg_compa_ratio,
        department_equity_ratio_delta=round(after_dept.avg_compa_ratio - before_dept.avg_compa_ratio, 4),
        old_department_health_score=before_dept.equity_health_score,
        new_department_health_score=after_dept.equity_health_score,
        old_company_health_score=before_report.summary.equity_health_score,
        new_company_health_score=after_report.summary.equity_health_score,
        company_health_score_delta=round(
            after_report.summary.equity_health_score - before_report.summary.equity_health_score, 1
        ),
        affected_peers=affected_peers,
        newly_flagged_peers_count=newly_flagged_count,
        estimated_annual_payroll_impact=payroll_delta,
        expected_loss_reduction=loss_reduction,
        recommendation_notes=notes,
    )
