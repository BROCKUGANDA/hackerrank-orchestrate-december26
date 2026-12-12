"""Confidence assessment with explained components (never a bare score)."""
from __future__ import annotations

from code.analytics import statistics as stats
from code.models.decisions import Candidate


def assess_candidate(cand: Candidate) -> dict:
    sec = cand.extra.get("secondary", {})
    den = sec.get("denominator") or 0
    components = {
        "sample_sufficiency": (
            "denominator >= 100" if den >= 100
            else "denominator 30-99" if den >= 30
            else "denominator below 30" if den > 0
            else "no denominator"
        ),
        "observation_maturity": cand.outcome_status,
        "metric_completeness": sec.get("status", "unavailable"),
        "comparability": "same-scope delivery" if cand.deliveries else "no delivery",
    }
    wilson = None
    if sec.get("status") == "confirmed" and sec.get("numerator") is not None and den:
        p, lo, hi = stats.wilson_interval(sec["numerator"], den)
        wilson = {"rate": p, "ci95": [lo, hi], "beta_posterior_mean": stats.beta_posterior_mean(sec["numerator"], den)}
    if cand.outcome_status != "confirmed":
        level = "unavailable"
    elif sec.get("status") != "confirmed":
        level = "low: protected metric not settled"
    elif 30 > den:
        level = "low: small denominator"
    elif 100 > den:
        level = "moderate"
    else:
        level = "high"
    return {"level": level, "components": components, "wilson": wilson}
