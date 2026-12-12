"""Independent decision audit: re-checks every allocation against caps,
eligibility, budget and reconciliation. Violations are corrected by
dropping or trimming allocations (deterministic layer always wins)."""
from __future__ import annotations

from code.agent.base import Component
from code.models.decisions import Finding


class DecisionAuditor(Component):
    name = "decision_auditor"

    def audit(self, ctx: dict, allocations: list[dict]) -> tuple[list[dict], Finding]:
        bundle = ctx["bundle"]
        by_key = {(c.ad_variant_id, c.scope_id): c for c in ctx["candidates"]}
        budget = float(bundle.budget_usd)
        scope_used: dict[str, float] = {}
        total = 0.0
        corrections: list[str] = []
        kept: list[dict] = []
        for a in allocations:
            cand = by_key.get((a["ad_variant_id"], a["scope"]["scope_id"]))
            amt = float(a["allocation_usd"])
            if cand is None:
                corrections.append(f"dropped unknown candidate {a['ad_variant_id']}/{a['scope']['scope_id']}")
                continue
            if cand.is_peer_ad or not cand.eligible_scope:
                corrections.append(f"dropped ineligible {cand.ad_variant_id}")
                continue
            cap = cand.cap_usd
            if cap != float("inf"):
                scope_left = cap - scope_used.get(cand.scope_id, 0.0) if cand.scope_cap_usd is not None else cap
                allowed = min(amt, scope_left, cap)
            else:
                allowed = amt
            if cand.ad_cap_usd is not None:
                allowed = min(allowed, cand.ad_cap_usd)
            allowed = min(allowed, budget - total)
            if 0 >= allowed:
                corrections.append(f"dropped zero-cap allocation {cand.ad_variant_id}")
                continue
            if allowed != amt:
                corrections.append(f"trimmed {cand.ad_variant_id} {amt} to {allowed}")
                a = dict(a)
                a["allocation_usd"] = round(allowed, 2)
            kept.append(a)
            total = round(total + float(a["allocation_usd"]), 2)
            scope_used[cand.scope_id] = scope_used.get(cand.scope_id, 0.0) + float(a["allocation_usd"])
        finding = Finding(self.name, f"audit corrections: {len(corrections)}",
                          data={"corrections": corrections, "allocated_total": total})
        return kept, finding
