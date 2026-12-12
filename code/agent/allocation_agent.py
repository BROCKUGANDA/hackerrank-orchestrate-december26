"""Allocation agent: selects the mode implied by the request template."""
from __future__ import annotations

import re

from code.analytics import forecasting as F
from code.analytics import metrics as M
from code.analytics import optimizer as O
from code.agent.base import Component
from code.models.decisions import Finding, MetricValue


class AllocationAgent(Component):
    name = "allocation_agent"

    def run(self, ctx: dict) -> Finding:
        bundle = ctx["bundle"]
        flags = ctx["brief"]["flags"]
        cands = ctx["candidates"]
        allocs: list[dict] = []
        mode = "standard"
        if flags.get("reservation"):
            mode = "reservation"
            allocs = self._reservation(ctx)
        elif flags.get("signed_block"):
            mode = "signed_block"
            allocs = self._signed_block(ctx)
        elif flags.get("fixed_options"):
            mode = "fixed_options"
            allocs = self._fixed_options(ctx)
        elif flags.get("net_block"):
            mode = "net_block"
            allocs = [dict(a) for a in O.allocate_single_best(cands, bundle.budget_usd)]
        else:
            shared_cap = ctx["brief"].get("shared_cap_usd")
            shared_ads = set(ctx["brief"].get("shared_cap_ads") or [])
            allocs = [dict(a) for a in O.allocate_standard(
                cands, bundle.objective, bundle.budget_usd,
                shared_cap_usd=shared_cap if shared_ads else None,
                shared_ads=shared_ads or None)]
            if shared_ads:
                mode = "shared_cap"
        for a in allocs:
            a.pop("_candidate", None)
        ctx["allocations"] = allocs
        ctx["allocation_mode"] = mode
        return Finding(self.name, f"mode={mode} allocations={len(allocs)}",
                       data={"mode": mode, "amounts": [a.get("allocation_usd") for a in allocs]})

    def _projected_primary(self, cand, value, name, unit):
        cand.primary = MetricValue(name=name, value=value, unit=unit, status="projected",
                                   report_ids=list(cand.outcome_report_ids))

    def _reservation(self, ctx):
        bundle = ctx["bundle"]
        incentive = float(bundle.request.get("incentive_cost_usd") or 0.0)
        best = None
        for cand in ctx["candidates"]:
            price = cand.ad_cap_usd
            if price is None or cand.unit_value_usd is None or cand.qualifying_outcomes is None:
                continue
            proj = F.project_outcomes(price, cand.spend_usd, cand.qualifying_outcomes)
            if proj is None:
                continue
            net = F.reservation_net(proj, cand.unit_value_usd, incentive, price)
            cand.extra["projected_outcomes"] = proj
            cand.extra["reservation_price"] = price
            self._projected_primary(cand, round(net, 2), "net_value", "USD")
            ok = (cand.secondary is not None and cand.secondary.status == "confirmed"
                  and cand.meets_limit is True and net > 0 and not cand.is_peer_ad)
            cand.fundable = bool(ok)
            if ok and (best is None or net > best[0]):
                best = (net, cand, price)
        if best is None:
            return []
        cand = best[1]
        return [{"ad_variant_id": cand.ad_variant_id, "scope": {"scope_id": cand.scope_id},
                 "allocation_usd": round(best[2], 2)}]

    def _signed_block(self, ctx):
        bundle = ctx["bundle"]
        best = None
        for cand in ctx["candidates"]:
            quoted = cand.ad_cap_usd
            if quoted is None or cand.qualifying_outcomes is None or quoted > bundle.budget_usd:
                continue
            proj = F.project_outcomes(quoted, cand.spend_usd, cand.qualifying_outcomes)
            if proj is None:
                continue
            cand.extra["projected_outcomes"] = proj
            cand.extra["quoted_block_usd"] = quoted
            self._projected_primary(cand, int(proj), "max_confirmed_outcomes", "count")
            ok = (cand.secondary is not None and cand.secondary.status == "confirmed"
                  and cand.meets_limit is True and proj > 0 and not cand.is_peer_ad)
            cand.fundable = bool(ok)
            if ok and (best is None or proj > best[0]):
                best = (proj, cand, quoted)
        if best is None:
            return []
        cand = best[1]
        return [{"ad_variant_id": cand.ad_variant_id, "scope": {"scope_id": cand.scope_id},
                 "allocation_usd": round(best[2], 2)}]

    def _scope_for_place(self, ctx, place: str, ad_id: str):
        for cand in ctx["candidates"]:
            region = (cand.scope.get("region") or "")
            if cand.ad_variant_id == ad_id and place.lower() in region.lower():
                return cand
        return None

    def _fixed_options(self, ctx):
        from code import questions as Q

        bundle = ctx["bundle"]
        question = bundle.request.get("question") or ""
        limit = float(bundle.secondary_limit_pct)
        operator = bundle.secondary_operator
        options: list[dict] = []
        for opt in Q.fixed_options(question):
            cand = self._scope_for_place(ctx, opt["place"], opt["ad_variant_id"])
            if cand is None:
                continue
            rate = None
            if opt.get("installs") and opt.get("expected_uninstalls") is not None:
                rate = 100.0 * opt["expected_uninstalls"] / opt["installs"]
            ok = rate is None or M.meets_operator(rate, operator, limit)
            cap_ok = cand.cap_usd + 1e-9 >= opt["amount"]
            options.append({
                "label": f"standalone {opt['ad_variant_id']} in {opt['place']}",
                "picks": [{"ad_variant_id": opt["ad_variant_id"], "scope": {"scope_id": cand.scope_id},
                           "allocation_usd": round(opt["amount"], 2)}],
                "projected": opt["projected_outcomes"],
                "feasible": bool(ok and cap_ok and opt["amount"] + 1e-9 >= 0 and bundle.budget_usd + 1e-9 >= opt["amount"]),
            })
        bm = re.search(r"spend \$([\d.,]+) on ([A-Za-z ]+?) (ad_\d+) for (\d+) qualifying orders and \$([\d.,]+) on ([A-Za-z ]+?) (ad_\d+) for (\d+)", question)
        if bm:
            parts = []
            total_proj = 0
            feasible = True
            um = re.search(r"projects (\d+) uninstall from (\d+) ([A-Za-z ]+?) installs and (\d+) from (\d+) ([A-Za-z ]+?) installs", question)
            rates = {}
            if um:
                rates[um.group(3).strip().lower()] = 100.0 * int(um.group(1)) / int(um.group(2))
                rates[um.group(6).strip().lower()] = 100.0 * int(um.group(4)) / int(um.group(5))
            for amt_s, place, ad_id, cnt_s in ((bm.group(1), bm.group(2), bm.group(3), bm.group(4)),
                                               (bm.group(5), bm.group(6), bm.group(7), bm.group(8))):
                cand = self._scope_for_place(ctx, place.strip(), ad_id)
                if cand is None:
                    feasible = False
                    break
                amt = float(amt_s)
                rate = rates.get(place.strip().lower())
                if rate is not None and not M.meets_operator(rate, operator, limit):
                    feasible = False
                if amt > cand.cap_usd + 1e-9:
                    feasible = False
                parts.append({"ad_variant_id": ad_id, "scope": {"scope_id": cand.scope_id},
                              "allocation_usd": round(amt, 2)})
                total_proj += int(cnt_s)
            total_amt = sum(p["allocation_usd"] for p in parts)
            if parts and total_amt > bundle.budget_usd + 1e-9:
                feasible = False
            if parts:
                options.append({"label": "two-market bundle", "picks": parts,
                                "projected": total_proj, "feasible": bool(feasible)})
        ctx["fixed_option_eval"] = options
        feasible_opts = [o for o in options if o["feasible"]]
        if not feasible_opts:
            return []
        best = max(feasible_opts, key=lambda o: o["projected"])
        return [dict(p) for p in best["picks"]]
