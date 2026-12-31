"""Equity Health Score calculation and pay-gap outlier detection."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Sequence, Tuple

from models.config import Settings
from models.schema import BandMetrics, EquityScoreBreakdown, EmployeeCompensation, SeverityLevel


SCORE_WEIGHTS: Dict[str, float] = {
    "outlier_health": 0.45,
    "dispersion_health": 0.30,
    "performance_alignment": 0.25,
}


def normalize_base_pay(amount: float, currency: str, settings: Settings) -> float:
    """Convert base pay into settings.reporting_currency using configured FX rates."""
    code = currency.strip().upper()
    if code == settings.reporting_currency:
        return round(amount, 2)
    if code not in settings.fx_rates:
        raise ValueError(
            f"Unsupported currency '{code}'. Add an FX rate for '{code}' in FX_RATES "
            f"to normalize into {settings.reporting_currency}."
        )
    rate = settings.fx_rates[code]
    reporting_rate = settings.fx_rates.get(settings.reporting_currency, 1.0)
    if reporting_rate <= 0:
        raise ValueError(f"Invalid reporting currency FX rate for '{settings.reporting_currency}'.")
    return round(amount * (rate / reporting_rate), 2)


def make_band_key(role: str, level: str) -> str:
    """Create a canonical normalized key for a (role, level) band."""
    return f"{role.strip().lower()}::{level.strip().lower()}"


def _percentile(sorted_values: Sequence[float], pct: float) -> float:
    """Linear-interpolated percentile helper for small/medium bands."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = (len(sorted_values) - 1) * pct
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return float(sorted_values[int(pos)])
    weight = pos - low
    return float(sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight)


def score_to_grade(score: float) -> Literal["A", "B", "C", "D", "F"]:
    """Map a 0–100 Equity Health Score to a letter grade."""
    if score >= 90.0:
        return "A"
    if score >= 80.0:
        return "B"
    if score >= 70.0:
        return "C"
    if score >= 60.0:
        return "D"
    return "F"


@dataclass
class EvaluatedBandEmployee:
    """Intermediate equity evaluation before flight-risk scoring."""

    employee: EmployeeCompensation
    normalized_base_pay: float
    band_key: str
    band_midpoint: float
    band_size: int
    compa_ratio: float
    compa_ratio_source: Literal["provided", "derived_band_median"]
    z_score: Optional[float]
    severity: SeverityLevel
    flag_reasons: List[str]
    target_base_pay: float
    remediation_gap: float
    is_performance_inversion: bool
    is_bottom_quartile: bool


def evaluate_equity(
    employees: Sequence[EmployeeCompensation],
    settings: Settings,
) -> Tuple[List[EvaluatedBandEmployee], List[BandMetrics], Dict[str, Dict[str, float]]]:
    """Compute band statistics, compa-ratios, outliers, and remediation gaps."""
    if not employees:
        return [], [], {}

    normalized_map: Dict[str, float] = {
        emp.employee_id: normalize_base_pay(emp.base_pay, emp.currency, settings)
        for emp in employees
    }

    grouped: Dict[str, List[EmployeeCompensation]] = defaultdict(list)
    for emp in employees:
        grouped[make_band_key(emp.role, emp.level)].append(emp)

    band_stats: Dict[str, Dict[str, float]] = {}
    evaluated: List[EvaluatedBandEmployee] = []
    band_metrics_list: List[BandMetrics] = []

    for band_key, members in sorted(grouped.items()):
        pays = sorted(normalized_map[m.employee_id] for m in members)
        headcount = len(pays)
        mean_pay = statistics.fmean(pays)
        median_pay = statistics.median(pays)
        p25 = _percentile(pays, 0.25)
        p75 = _percentile(pays, 0.75)
        min_pay = pays[0]
        max_pay = pays[-1]
        iqr = p75 - p25
        spread_ratio = (max_pay - min_pay) / median_pay if median_pay > 0 else 0.0
        stdev = statistics.pstdev(pays) if headcount > 1 else 0.0
        cv = stdev / mean_pay if mean_pay > 0 else 0.0

        band_stats[band_key] = {
            "headcount": float(headcount),
            "mean": mean_pay,
            "median": median_pay,
            "p25": p25,
            "p75": p75,
            "min": min_pay,
            "max": max_pay,
            "iqr": iqr,
            "spread_ratio": spread_ratio,
            "stdev": stdev,
            "cv": cv,
        }

        band_compas: List[float] = []
        flagged_count = 0
        underpaid_count = 0
        overpaid_count = 0
        remediation_total = 0.0

        for emp in members:
            norm_pay = normalized_map[emp.employee_id]
            if emp.compa_ratio is not None:
                compa = float(emp.compa_ratio)
                compa_source: Literal["provided", "derived_band_median"] = "provided"
                effective_midpoint = norm_pay / compa if compa > 0 else median_pay
            else:
                compa = norm_pay / median_pay if median_pay > 0 else 1.0
                compa_source = "derived_band_median"
                effective_midpoint = median_pay

            band_compas.append(compa)
            z_score = (norm_pay - mean_pay) / stdev if headcount >= 4 and stdev > 0 else None

            reasons: List[str] = []
            severity: SeverityLevel = "healthy"
            is_perf_inversion = False
            comparable_band = headcount >= settings.min_band_size

            if compa < settings.underpaid_critical_compa:
                severity = "critical"
                reasons.append(
                    f"Compa-ratio {compa:.2f} below critical threshold ({settings.underpaid_critical_compa:.2f})"
                )
            elif compa < settings.underpaid_warning_compa:
                severity = "warning"
                reasons.append(
                    f"Compa-ratio {compa:.2f} below warning threshold ({settings.underpaid_warning_compa:.2f})"
                )
            elif compa > settings.overpaid_warning_compa:
                severity = "overpaid"
                reasons.append(
                    f"Compa-ratio {compa:.2f} exceeds upper band threshold ({settings.overpaid_warning_compa:.2f})"
                )

            if (
                emp.performance_rating >= settings.performance_inversion_rating
                and compa < settings.performance_inversion_compa
            ):
                is_perf_inversion = True
                reasons.append(
                    f"High performer ({emp.performance_rating:.1f}/5.0) paid below {settings.performance_inversion_compa:.2f} compa-ratio"
                )
                if severity == "healthy":
                    severity = "warning"

            if comparable_band and headcount >= 4 and iqr > 0:
                lower_fence = p25 - 1.5 * iqr
                upper_fence = p75 + 1.5 * iqr
                if norm_pay < lower_fence:
                    reasons.append("Statistical IQR lower outlier within role/level band")
                    if severity == "healthy":
                        severity = "warning"
                elif norm_pay > upper_fence:
                    reasons.append("Statistical IQR upper outlier within role/level band")
                    if severity == "healthy":
                        severity = "overpaid"

            if comparable_band and z_score is not None and abs(z_score) >= 1.75:
                direction = "below" if z_score < 0 else "above"
                reasons.append(f"Band z-score outlier ({z_score:+.2f}σ {direction} peer mean)")

            target_pay = norm_pay
            gap = 0.0
            if severity in ("warning", "critical"):
                target_candidate = effective_midpoint * settings.target_remediation_compa
                if target_candidate > norm_pay:
                    target_pay = round(target_candidate, 2)
                    gap = round(target_pay - norm_pay, 2)

            if severity != "healthy":
                flagged_count += 1
            if severity in ("warning", "critical"):
                underpaid_count += 1
                remediation_total += gap
            elif severity == "overpaid":
                overpaid_count += 1

            is_bottom_q = headcount >= 3 and norm_pay <= p25

            evaluated.append(
                EvaluatedBandEmployee(
                    employee=emp,
                    normalized_base_pay=norm_pay,
                    band_key=band_key,
                    band_midpoint=round(effective_midpoint, 2),
                    band_size=headcount,
                    compa_ratio=round(compa, 4),
                    compa_ratio_source=compa_source,
                    z_score=round(z_score, 3) if z_score is not None else None,
                    severity=severity,
                    flag_reasons=reasons,
                    target_base_pay=target_pay,
                    remediation_gap=gap,
                    is_performance_inversion=is_perf_inversion,
                    is_bottom_quartile=is_bottom_q,
                )
            )

        band_metrics_list.append(
            BandMetrics(
                band_key=band_key,
                role=members[0].role,
                level=members[0].level,
                headcount=headcount,
                mean_pay=round(mean_pay, 2),
                median_pay=round(median_pay, 2),
                p25_pay=round(p25, 2),
                p75_pay=round(p75, 2),
                min_pay=round(min_pay, 2),
                max_pay=round(max_pay, 2),
                iqr=round(iqr, 2),
                spread_ratio=round(spread_ratio, 4),
                coefficient_of_variation=round(cv, 4),
                avg_compa_ratio=round(statistics.fmean(band_compas), 4),
                flagged_count=flagged_count,
                underpaid_count=underpaid_count,
                overpaid_count=overpaid_count,
                remediation_total=round(remediation_total, 2),
                currency=settings.reporting_currency,
            )
        )

    return evaluated, band_metrics_list, band_stats


def compute_equity_health_score(
    evaluated: Sequence[EvaluatedBandEmployee],
    band_stats: Dict[str, Dict[str, float]],
    settings: Settings,
) -> EquityScoreBreakdown:
    """Compute a transparent 0–100 composite Equity Health Score."""
    if not evaluated:
        return EquityScoreBreakdown(
            overall_score=100.0,
            grade="A",
            outlier_health_score=100.0,
            dispersion_health_score=100.0,
            performance_alignment_score=100.0,
            weights=dict(SCORE_WEIGHTS),
        )

    n = len(evaluated)

    # 1. Outlier health (45%): penalizes prevalence and severity of pay outliers
    weighted_penalties = 0.0
    for item in evaluated:
        if item.severity == "critical":
            weighted_penalties += 2.2
        elif item.severity == "warning":
            weighted_penalties += 1.2
        elif item.severity == "overpaid":
            weighted_penalties += 0.9
    outlier_penalty = (weighted_penalties / n) * 100.0
    outlier_score = max(0.0, min(100.0, 100.0 - outlier_penalty))

    # 2. Band dispersion / compression health (30%): penalizes wide pay spread in comparable bands
    active_bands = {item.band_key for item in evaluated}
    spread_values = [
        band_stats[key]["spread_ratio"]
        for key in active_bands
        if key in band_stats and band_stats[key]["headcount"] >= settings.min_band_size
    ]
    if spread_values:
        avg_spread = statistics.fmean(spread_values)
        # Ideal spread <= 0.12; > 0.52 degrades heavily
        excess_spread = max(0.0, avg_spread - 0.10)
        dispersion_score = max(0.0, min(100.0, 100.0 - excess_spread * 160.0))
    else:
        dispersion_score = 100.0

    # 3. Performance-equity alignment (25%): penalizes high performers paid below compa target
    high_performers = [
        item for item in evaluated if item.employee.performance_rating >= settings.performance_inversion_rating
    ]
    if high_performers:
        inverted = sum(1 for item in high_performers if item.is_performance_inversion)
        inversion_rate = inverted / len(high_performers)
        alignment_score = max(0.0, min(100.0, 100.0 - inversion_rate * 100.0))
    else:
        alignment_score = 100.0

    overall = (
        outlier_score * SCORE_WEIGHTS["outlier_health"]
        + dispersion_score * SCORE_WEIGHTS["dispersion_health"]
        + alignment_score * SCORE_WEIGHTS["performance_alignment"]
    )
    overall = round(max(0.0, min(100.0, overall)), 1)

    return EquityScoreBreakdown(
        overall_score=overall,
        grade=score_to_grade(overall),
        outlier_health_score=round(outlier_score, 1),
        dispersion_health_score=round(dispersion_score, 1),
        performance_alignment_score=round(alignment_score, 1),
        weights=dict(SCORE_WEIGHTS),
    )
