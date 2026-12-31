"""Tests for core equity scoring, flight risk, ripple simulator, and CFO budget amortization."""

from __future__ import annotations

from pathlib import Path

import pytest

from connectors.csv_adapter import CSVExcelConnector
from engine.auditor import run_audit
from engine.budget import build_budget_plan
from engine.flight_risk import estimate_flight_risk, estimate_turnover_cost
from engine.simulator import simulate_raise
from models.config import Settings
from models.schema import EmployeeCompensation

ROOT = Path(__file__).resolve().parent.parent


def _sample_employees():
    return CSVExcelConnector(source_path=ROOT / "data" / "sample_payroll.csv").fetch_employees()


def test_balanced_band_scores_higher_than_skewed_band():
    settings = Settings()
    balanced = [
        EmployeeCompensation(
            employee_id=f"B-{i}",
            department="Eng",
            role="Engineer",
            level="L4",
            base_pay=150000 + i * 1000,
            performance_rating=4.0,
            tenure_months=24,
        )
        for i in range(4)
    ]
    skewed = [
        EmployeeCompensation(
            employee_id="S-1",
            department="Eng",
            role="Engineer",
            level="L4",
            base_pay=110000,
            performance_rating=4.8,
            tenure_months=30,
        ),
        EmployeeCompensation(
            employee_id="S-2",
            department="Eng",
            role="Engineer",
            level="L4",
            base_pay=150000,
            performance_rating=3.5,
            tenure_months=30,
        ),
        EmployeeCompensation(
            employee_id="S-3",
            department="Eng",
            role="Engineer",
            level="L4",
            base_pay=155000,
            performance_rating=3.6,
            tenure_months=30,
        ),
        EmployeeCompensation(
            employee_id="S-4",
            department="Eng",
            role="Engineer",
            level="L4",
            base_pay=195000,
            performance_rating=3.4,
            tenure_months=48,
        ),
    ]

    balanced_report = run_audit(balanced, settings)
    skewed_report = run_audit(skewed, settings)

    assert balanced_report.summary.equity_health_score > skewed_report.summary.equity_health_score
    assert balanced_report.summary.flagged_count == 0
    assert skewed_report.summary.flagged_count >= 2


def test_sample_audit_detects_outliers_and_derives_missing_compa():
    settings = Settings()
    report = run_audit(_sample_employees(), settings)

    assert 0.0 <= report.summary.equity_health_score <= 100.0
    assert report.summary.total_employees == 40
    assert report.summary.critical_count >= 3
    assert report.summary.warning_count >= 2
    assert report.summary.overpaid_count >= 2
    assert report.summary.total_remediation_cost > 0

    emp_1008 = next(r for r in report.employees if r.employee_id == "EMP-1008")
    assert emp_1008.compa_ratio_source == "derived_band_median"
    assert 0.95 <= emp_1008.compa_ratio <= 1.05


def test_unsupported_currency_raises_value_error():
    settings = Settings()
    employees = [
        EmployeeCompensation(
            employee_id="C-1",
            department="Ops",
            role="Analyst",
            level="L2",
            base_pay=50000,
            performance_rating=3.5,
            tenure_months=12,
            currency="ZZZ",
        )
    ]
    with pytest.raises(ValueError, match="Unsupported currency"):
        run_audit(employees, settings)


def test_flight_risk_and_turnover_cost():
    settings = Settings()
    high_score, high_tier, _, high_prob = estimate_flight_risk(
        compa_ratio=0.80,
        performance_rating=4.8,
        tenure_months=32,
        is_bottom_quartile=True,
    )
    low_score, low_tier, _, low_prob = estimate_flight_risk(
        compa_ratio=1.03,
        performance_rating=3.4,
        tenure_months=8,
        is_bottom_quartile=False,
    )

    assert high_score > low_score
    assert high_tier in ("high", "critical")
    assert low_tier == "low"
    assert high_prob > low_prob

    junior_cost, _ = estimate_turnover_cost(100000, "L2", 0.30, settings)
    senior_cost, _ = estimate_turnover_cost(100000, "L4", 0.30, settings)
    assert senior_cost > junior_cost


def test_ripple_effect_simulator_is_pure_and_tracks_deltas():
    settings = Settings()
    employees = _sample_employees()
    original_pay = next(e.base_pay for e in employees if e.employee_id == "EMP-1004")

    sim = simulate_raise(
        employees=employees,
        employee_id="EMP-1004",
        settings=settings,
        proposed_base_pay=114000,
    )

    # Input model list must remain unmutated
    assert next(e.base_pay for e in employees if e.employee_id == "EMP-1004") == original_pay
    assert sim.old_base_pay == 96000
    assert sim.new_base_pay == 114000
    assert sim.new_compa_ratio > sim.old_compa_ratio
    assert sim.new_flight_risk_score < sim.old_flight_risk_score
    assert sim.old_severity == "critical"
    assert sim.new_severity == "healthy"
    assert len(sim.affected_peers) == 4


def test_budget_amortization_quarters_and_strategies():
    settings = Settings()
    report = run_audit(_sample_employees(), settings)

    for quarters in (1, 2, 4):
        plan_even = build_budget_plan(report, quarters=quarters, strategy="even")
        plan_risk = build_budget_plan(report, quarters=quarters, strategy="risk_prioritized")

        assert len(plan_even.schedule) == quarters
        assert len(plan_risk.schedule) == quarters
        assert round(sum(q.annualized_raise_added for q in plan_even.schedule), 2) == pytest.approx(
            plan_even.total_annualized_remediation, abs=0.02
        )
        assert round(sum(q.annualized_raise_added for q in plan_risk.schedule), 2) == pytest.approx(
            plan_risk.total_annualized_remediation, abs=0.02
        )
        assert plan_risk.schedule[-1].cumulative_risk_reduction_pct == 100.0
        assert plan_risk.year1_total_cash_impact <= plan_risk.total_annualized_remediation
