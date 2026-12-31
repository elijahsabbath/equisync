"""Pure analytics engine operating strictly on canonical compensation models."""

from engine.auditor import run_audit
from engine.budget import build_budget_plan
from engine.equity import (
    compute_equity_health_score,
    normalize_base_pay,
    score_to_grade,
)
from engine.flight_risk import estimate_flight_risk, estimate_turnover_cost
from engine.simulator import simulate_raise

__all__ = [
    "run_audit",
    "build_budget_plan",
    "simulate_raise",
    "compute_equity_health_score",
    "normalize_base_pay",
    "score_to_grade",
    "estimate_flight_risk",
    "estimate_turnover_cost",
]
