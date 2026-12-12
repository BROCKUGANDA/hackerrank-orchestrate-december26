"""Constrained allocation engine.

Standard mode: greedy in objective rank order, each fundable candidate up to
min(remaining budget, remaining scope cap, ad cap) — matching the worked
sample plans, where allocations equal caps truncated by remaining budget.
Special modes (signed block, reservation, fixed options, shared cap) are
selected by the allocation agent from parsed request templates.
"""
from __future__ import annotations

from code.models.decisions import Candidate


def rank_candidates(candidates: list[Candidate], objective: str) -> list[Candidate]:
    """Fundable candidates in funding priority order (best primary first)."""

    def key(c: Candidate):
        v = c.primary.value if c.primary else None
        sec = c.secondary.value if c.secondary else None
        if objective == "cost_per_outcome":
            primary_key = v if v is not None else float("inf")
        elif objective == "net_value":
            # Rank by net contribution per dollar of observed spend (case_12 wording).
            if v is None or c.spend_usd == 0:
                primary_key = float("inf")
            else:
                primary_key = -(v / c.spend_usd)
        else:  # max_confirmed_outcomes
            primary_key = -(v or 0)
        # compliant secondary rate preferred on ties (lower for caps, higher for floors)
        if c.secondary_operator in (">=", ">"):
            sec_key = -(sec) if sec is not None else float("inf")
        else:
            sec_key = sec if sec is not None else float("inf")
        return (primary_key, sec_key, c.ad_variant_id, c.scope_id)

    return sorted([c for c in candidates if c.fundable], key=key)


def allocate_standard(candidates: list[Candidate], objective: str, budget: float,
                      shared_cap_usd: float | None = None,
                      shared_ads: set[str] | None = None) -> list[dict]:
    remaining = float(budget)
    scope_used: dict[str, float] = {}
    shared_used = 0.0
    out: list[dict] = []
    for c in rank_candidates(candidates, objective):
        if 0 >= remaining:
            break
        cap = c.cap_usd
        if cap == float("inf"):
            amt = remaining
        else:
            amt = cap
        # remaining scope cap
        if c.scope_cap_usd is not None:
            scope_left = c.scope_cap_usd - scope_used.get(c.scope_id, 0.0)
            amt = min(amt, scope_left)
        amt = min(amt, remaining)
        if shared_cap_usd is not None and shared_ads and c.ad_variant_id in shared_ads:
            amt = min(amt, shared_cap_usd - shared_used)
        if 0 >= amt:
            continue
        amt = round(amt, 2)
        out.append({"ad_variant_id": c.ad_variant_id, "scope": {"scope_id": c.scope_id},
                    "allocation_usd": amt, "_candidate": c})
        remaining = round(remaining - amt, 2)
        scope_used[c.scope_id] = scope_used.get(c.scope_id, 0.0) + amt
        if shared_cap_usd is not None and shared_ads and c.ad_variant_id in shared_ads:
            shared_used += amt
    return out


def allocate_single_best(candidates: list[Candidate], budget: float) -> list[dict]:
    """One block/reservation only: best fundable candidate at its full cap."""
    fundable = [c for c in candidates if c.fundable]
    if not fundable:
        return []
    ranked = rank_candidates(candidates, fundable[0].primary.name if fundable[0].primary else "")
    best = ranked[0] if ranked else None
    if best is None:
        return []
    amt = min(budget, best.cap_usd)
    if 0 >= amt:
        return []
    return [{"ad_variant_id": best.ad_variant_id, "scope": {"scope_id": best.scope_id},
             "allocation_usd": round(amt, 2), "_candidate": best}]


def allocate_fixed_option_candidates(picks: list[dict], budget: float) -> list[dict]:
    """Fixed booking options: exact quoted amounts, already feasibility-checked."""
    total = sum(p["allocation_usd"] for p in picks)
    if total > budget + 1e-9:
        return []
    return [dict(p) for p in picks]
