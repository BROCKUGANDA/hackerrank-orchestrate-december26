"""Primary/secondary metric reconstruction from temporal reports.

Safe division everywhere: a missing or zero denominator yields status
`unavailable` with value None, never a fabricated zero.
"""
from __future__ import annotations

from code.models.decisions import Candidate, MetricValue

LT = chr(60)
LE = chr(60) + "="
GT = chr(62)
GE = chr(62) + "="


def rate_pct(numerator, denominator):
    if numerator is None or denominator is None or denominator == 0:
        return None
    return 100.0 * numerator / denominator


def meets_operator(value: float, operator: str, limit: float) -> bool:
    eps = 1e-9
    if operator == LE:
        return limit + eps >= value
    if operator == LT:
        return limit > value + eps
    if operator == GE:
        return value + eps >= limit
    if operator == GT:
        return value > limit + eps
    return False


def better_rate(a: float | None, b: float | None, operator: str) -> bool:
    """True if rate a is more compliant than rate b under the operator."""
    if a is None:
        return False
    if b is None:
        return True
    if operator == GE or operator == GT:
        return a > b
    return b > a


def compute_primary(cand: Candidate, objective: str, unit_value_usd: float | None,
                    incentive_usd: float | None = None) -> MetricValue:
    """Primary metric for one candidate from its settled outcome evidence."""
    outcomes = cand.qualifying_outcomes
    spend = cand.spend_usd
    if cand.outcome_status == "pending":
        return MetricValue(name=objective, value=None, unit="USD" if objective != "max_confirmed_outcomes" else "count",
                           status="pending", report_ids=list(cand.outcome_report_ids),
                           settles_on=cand.outcome_settles_on)
    if outcomes is None:
        return MetricValue(name=objective, value=None, unit="USD" if objective != "max_confirmed_outcomes" else "count",
                           status="unavailable", report_ids=list(cand.outcome_report_ids))
    if objective == "max_confirmed_outcomes":
        return MetricValue(name=objective, value=int(outcomes), unit="count", status="confirmed",
                           report_ids=list(cand.outcome_report_ids))
    if objective == "net_value":
        if unit_value_usd is None:
            return MetricValue(name=objective, value=None, unit="USD", status="unavailable",
                               report_ids=list(cand.outcome_report_ids))
        per_unit = unit_value_usd - (incentive_usd or 0.0)
        value = outcomes * per_unit - spend
        return MetricValue(name=objective, value=value, unit="USD", status="confirmed",
                           report_ids=list(cand.outcome_report_ids))
    # cost_per_outcome (default)
    if outcomes == 0:
        return MetricValue(name=objective, value=None, unit="USD", status="unavailable",
                           report_ids=list(cand.outcome_report_ids))
    return MetricValue(name=objective, value=spend / outcomes, unit="USD", status="confirmed",
                       report_ids=list(cand.outcome_report_ids))


def compute_secondary(cand: Candidate, metric_name: str, operator: str, limit_pct: float) -> MetricValue:
    """Secondary metric value/status/meets_limit from pooled numerator/denominator."""
    extra = cand.extra.get("secondary", {})
    status = extra.get("status", "unavailable")
    num = extra.get("numerator")
    den = extra.get("denominator")
    value = rate_pct(num, den) if status == "confirmed" else None
    meets = None
    if status == "confirmed" and value is not None:
        meets = meets_operator(value, operator, limit_pct)
    return MetricValue(
        name=metric_name,
        value=value,
        unit="percent",
        status=status,
        report_ids=list(extra.get("report_ids", [])),
        numerator=num if status == "confirmed" else None,
        denominator=den if status == "confirmed" else None,
        settles_on=extra.get("settles_on"),
        meets_limit=meets,
    )
