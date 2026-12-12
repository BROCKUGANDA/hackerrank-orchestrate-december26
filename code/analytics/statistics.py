"""Small-sample statistics: Wilson intervals and beta-binomial smoothing.

Used only where denominators exist; pending observations manufacture no
confidence (callers must check status first).
"""
from __future__ import annotations

import math


def wilson_interval(numerator: int, denominator: int, z: float = 1.96):
    if denominator == 0:
        return (None, None, None)
    p = numerator / denominator
    z2 = z * z
    denom = 1.0 + z2 / denominator
    centre = (p + z2 / (2 * denominator)) / denom
    half = (z * math.sqrt(p * (1 - p) / denominator + z2 / (4 * denominator * denominator))) / denom
    return (p, max(0.0, centre - half), min(1.0, centre + half))


def beta_posterior_mean(numerator: int, denominator: int, prior_a: float = 1.0, prior_b: float = 1.0) -> float:
    if denominator == 0:
        return prior_a / (prior_a + prior_b)
    return (numerator + prior_a) / (denominator + prior_a + prior_b)


def cost_per_outcome_interval(spend: float, outcomes: int, z: float = 1.96):
    """Poisson-based interval for cost per outcome (normal approx on counts)."""
    if outcomes == 0:
        return (None, None, None)
    point = spend / outcomes
    se_count = math.sqrt(outcomes)
    lo_count = max(0.5, outcomes - z * se_count)
    hi_count = outcomes + z * se_count
    return (point, spend / hi_count, spend / lo_count)
