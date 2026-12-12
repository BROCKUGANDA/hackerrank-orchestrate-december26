"""Performance analyst: primary/secondary metrics, confidence, fundability.

Fundability (deterministic gates, model layer may never override):
eligible non-peer ad in eligible scope, scope cap present and positive,
ad cap absent or positive, primary confirmed with usable value,
secondary confirmed and meets the request operator/limit.
Special templates (signed block / reservation / projections) adjust the
primary value and fundability in the allocation agent.
"""
from __future__ import annotations

from code.analytics import metrics as M
from code.analytics import uncertainty as U
from code.agent.base import Component
from code.models.decisions import Finding


class PerformanceAnalyst(Component):
    name = "performance_analyst"

    def run(self, ctx: dict) -> Finding:
        bundle = ctx["bundle"]
        req = bundle.request
        incentive = req.get("incentive_cost_usd")
        for cand in ctx["candidates"]:
            cand.primary = M.compute_primary(cand, bundle.objective, cand.unit_value_usd,
                                             float(incentive) if incentive is not None else None)
            cand.secondary = M.compute_secondary(
                cand, bundle.secondary_metric, bundle.secondary_operator,
                float(bundle.secondary_limit_pct))
            cand.secondary_operator = bundle.secondary_operator
            cand.secondary_limit = float(bundle.secondary_limit_pct)
            cand.meets_limit = cand.secondary.meets_limit if cand.secondary else None
            cand.confidence = U.assess_candidate(cand)
            cand.fundable = self._fundable(cand)
        n = sum(1 for c in ctx["candidates"] if c.fundable)
        return Finding(self.name, f"{n} fundable candidates",
                       data={"fundable_count": n})

    @staticmethod
    def _fundable(cand) -> bool:
        if cand.is_peer_ad or not cand.eligible_scope:
            return False
        if cand.scope_cap_usd is None or 0 >= cand.scope_cap_usd:
            return False
        if cand.ad_cap_usd is not None and 0 >= cand.ad_cap_usd:
            return False
        if cand.primary is None or cand.primary.status != "confirmed" or cand.primary.value is None:
            return False
        if cand.secondary is None or cand.secondary.status != "confirmed":
            return False
        return cand.meets_limit is True
