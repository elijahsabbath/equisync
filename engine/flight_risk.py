"""Predictive flight-risk heuristic and turnover cost estimation."""

from __future__ import annotations

from typing import Dict, Tuple

from models.config import Settings
from models.schema import RiskTier


def _risk_tier(score: float) -> RiskTier:
    if score >= 75.0:
        return "critical"
    if score >= 55.0:
        return "high"
    if score >= 30.0:
        return "medium"
    return "low"


def _tenure_risk_points(tenure_months: int) -> float:
    """Classic mobility curve: peaks around 18–48 months post-onboarding."""
    if tenure_months < 6:
        return 3.0
    if tenure_months < 12:
        return 6.0
    if tenure_months < 18:
        return 9.5
    if tenure_months <= 48:
        return 14.0
    if tenure_months <= 72:
        return 9.0
    return 5.5


def estimate_flight_risk(
    compa_ratio: float,
    performance_rating: float,
    tenure_months: int,
    is_bottom_quartile: bool,
) -> Tuple[float, RiskTier, Dict[str, float], float]:
    """Compute a transparent 0–100 flight-risk heuristic and annual attrition probability.

    Returns ``(risk_score, risk_tier, factor_breakdown, annual_attrition_probability)``.
    """
    # 1. Pay lag component (0–50 pts): steep ramp below 1.00 compa-ratio
    if compa_ratio >= 1.05:
        pay_lag_pts = 2.0
    elif compa_ratio >= 1.0:
        pay_lag_pts = 6.0 * (1.05 - compa_ratio) / 0.05 + 2.0
    else:
        lag = 1.0 - compa_ratio
        pay_lag_pts = min(50.0, 8.0 + lag * 210.0)

    # 2. Performance mobility component (0–25 pts): top performers have higher external demand
    if performance_rating >= 4.5:
        perf_base = 17.0
    elif performance_rating >= 4.0:
        perf_base = 12.0
    elif performance_rating >= 3.5:
        perf_base = 6.0
    else:
        perf_base = 3.0

    # Amplify performance risk when employee is also underpaid
    underpaid_amp = 1.45 if compa_ratio < 0.90 else (1.15 if compa_ratio < 0.95 else 0.70)
    perf_pts = min(25.0, perf_base * underpaid_amp)

    # 3. Tenure curve component (0–15 pts)
    tenure_pts = min(15.0, _tenure_risk_points(tenure_months))

    # 4. Peer-compression / bottom-quartile component (0–10 pts)
    compression_pts = 10.0 if is_bottom_quartile and compa_ratio < 0.98 else (4.0 if is_bottom_quartile else 0.0)

    raw_score = pay_lag_pts + perf_pts + tenure_pts + compression_pts
    score = round(max(0.0, min(100.0, raw_score)), 1)
    tier = _risk_tier(score)

    # Map heuristic score (0–100) into realistic annual attrition probability (5%–65%)
    probability = round(0.05 + (score / 100.0) * 0.60, 4)

    factors = {
        "pay_lag": round(pay_lag_pts, 1),
        "performance_demand": round(perf_pts, 1),
        "tenure_curve": round(tenure_pts, 1),
        "peer_compression": round(compression_pts, 1),
    }
    return score, tier, factors, probability


def estimate_turnover_cost(
    normalized_base_pay: float,
    level: str,
    annual_attrition_probability: float,
    settings: Settings,
) -> Tuple[float, float]:
    """Estimate gross replacement cost and risk-adjusted expected annual attrition loss."""
    multiplier = settings.get_turnover_multiplier(level)
    turnover_cost = round(normalized_base_pay * multiplier, 2)
    expected_loss = round(turnover_cost * annual_attrition_probability, 2)
    return turnover_cost, expected_loss
