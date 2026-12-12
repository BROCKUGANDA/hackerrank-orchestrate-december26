"""Experiment analyst: completed A/B findings + proposed future tests."""
from __future__ import annotations

from code.analytics import comparisons as AB
from code.analytics import metrics as M
from code.agent.base import Component
from code.agent.brief_analyst import outcome_phrase, secondary_phrase
from code.models.decisions import Finding


def _fmt_money(v):
    return f"${v:,.2f}" if v is not None else "unavailable"


class ExperimentAnalyst(Component):
    name = "experiment_analyst"

    def run(self, ctx: dict) -> Finding:
        ctx["comparisons"] = []
        bundle = ctx["bundle"]
        repo = ctx["repo"]
        flags = ctx["brief"]["flags"]
        delivery_ids = {d["delivery_id"] for cands in bundle.deliveries.values() for d in cands}
        comps = repo.ab_comparisons_for_deliveries(delivery_ids, bundle.as_of)
        analyzed = []
        # Include a completed comparison when the request invokes it, or when its
        # arm ads are candidates in scope and the question discusses a test/contrast.
        q = (bundle.request.get("question") or "").lower()
        invoke = any(k in q for k in ("completed", "finished test", "both arms", "comparison", "contrast",
                                      "recover the observed difference", "which version should we fund", "a/b"))
        for comp in comps:
            if not invoke:
                continue
            res = AB.analyze(repo, comp, bundle.success_event, bundle.secondary_metric,
                             bundle.secondary_operator, float(bundle.secondary_limit_pct), bundle.as_of)
            analyzed.append(self._analyzed_entry(ctx, res))
        ctx["comparisons"].extend(analyzed)
        ctx["ab_analysis"] = analyzed
        proposed = self._proposed(ctx)
        if proposed:
            ctx["comparisons"].append(proposed)
        return Finding(self.name, f"analyzed={len(analyzed)} proposed={1 if proposed else 0}",
                       data={"ab_ids": [a.get("comparison_id") for a in analyzed]})

    def _analyzed_entry(self, ctx, res):
        bundle = ctx["bundle"]
        limit = float(bundle.secondary_limit_pct)
        operator = bundle.secondary_operator
        parts = []
        for arm_id in res["arms"]:
            st = res["stats"][arm_id]
            dids = ", ".join(res["arm_deliveries"][arm_id])
            if st["cost_per_outcome"] is not None:
                prim = f"{_fmt_money(st['cost_per_outcome'])} per outcome ({st['outcomes']} outcomes on {_fmt_money(st['spend_usd'])})"
            elif st["outcome_status"] == "pending":
                prim = "primary outcome pending"
            else:
                prim = "primary outcome unavailable"
            if st["secondary_status"] == "confirmed" and st["secondary_rate"] is not None:
                meets = M.meets_operator(st["secondary_rate"], operator, limit)
                sec = (f"secondary {st['secondary_rate']:.2f}% ({st['secondary_numerator']} of "
                       f"{st['secondary_denominator']}) {'met' if meets else 'missed'} the {limit:g}% limit")
            elif st["secondary_status"] == "pending":
                sec = f"secondary pending (expected {st['secondary_settles_on']})"
            else:
                sec = "secondary unavailable"
            parts.append(f"{arm_id} ({dids}): {_fmt_money(st['spend_usd'])} spend, {prim}, {sec}.")
        text = " ".join(parts)
        if not res["isolates_single_element"]:
            text += " The arms differ in more than one element, so the result compares the full ads and does not credit one element alone."
        return {
            "status": "analyzed",
            "comparison_id": res["comparison_id"],
            "arms": list(res["arms"]),
            "varied": res["varied"],
            "held_fixed": res["held_fixed"],
            "finding": text,
            "_evidence_ids": res["evidence_ids"]
            + [rid for st in res["stats"].values() for rid in st["outcome_report_ids"] + st["secondary_report_ids"]],
        }

    def _primary_phrase(self, bundle):
        if bundle.objective == "net_value":
            return "net contribution improves"
        if bundle.objective == "max_confirmed_outcomes":
            return "produces more confirmed outcomes"
        return "cost per " + outcome_phrase(bundle.success_event) + " falls"

    def _proposed(self, ctx):
        bundle = ctx["bundle"]
        flags = ctx["brief"]["flags"]
        trigger = (flags.get("asks_test") or flags.get("test_slot") or flags.get("shared_cap")
                   or bool(ctx.get("creative_context")))
        if not trigger:
            return None
        allocs = ctx.get("allocations") or []
        by_key = {(c.ad_variant_id, c.scope_id): c for c in ctx["candidates"]}
        base_cand = None
        if allocs:
            a = allocs[0]
            base_cand = by_key.get((a["ad_variant_id"], a["scope"]["scope_id"]))
        if base_cand is None:
            fundable = [c for c in ctx["candidates"] if c.fundable]
            base_cand = fundable[0] if fundable else (ctx["candidates"][0] if ctx["candidates"] else None)
        if base_cand is None:
            return None
        scope = base_cand.scope
        cctx = ctx.get("creative_context", {})
        if "video_opening" in cctx:
            varied = ["opening shot"]
            arms = ["Current opening", "Later segment shown first"]
            held = ["copy", "CTA", "offer", str(scope.get("audience") or "audience"), str(scope.get("channel") or "placement")]
        elif "copy_pick" in cctx:
            varied = [ctx["creative_recommendations"][0]["element"]] if ctx.get("creative_recommendations") else ["copy wording"]
            arms = [f"Current {base_cand.ad_variant_id} copy",
                    f"{base_cand.ad_variant_id} with the explicit instruction"]
            held = ["audience", "placement", "offer", "CTA", "media budget per arm"]
        elif "peer" in cctx:
            varied = ["approved delivery copy"]
            arms = [f"Current {base_cand.ad_variant_id} copy",
                    f"{base_cand.ad_variant_id} with the approved delivery message"]
            held = ["price", "placement", "audience"]
        else:
            varied = ["creative variant"]
            arms = [f"Current {base_cand.ad_variant_id}", "Challenger variant"]
            held = ["audience", "placement", "offer"]
        entry = {
            "status": "proposed",
            "comparison_id": None,
            "arms": arms,
            "varied": varied,
            "held_fixed": held,
            "decision_rule": self._decision_rule(ctx, base_cand),
        }
        prices = ctx["brief"].get("test_prices") or {}
        if prices.get("estimated_cost_usd") is not None:
            unalloc = float(bundle.budget_usd) - sum(float(a["allocation_usd"]) for a in allocs)
            entry["estimated_cost_usd"] = prices["estimated_cost_usd"]
            entry["available_for_test_usd"] = round(unalloc, 2)
            entry["fits_budget"] = prices["estimated_cost_usd"] + 1e-9 >= 0 and unalloc + 1e-9 >= prices["estimated_cost_usd"]
            fd = self._fits_deadline(ctx, base_cand, prices)
            if fd is not None:
                entry["fits_deadline"] = fd
        return entry

    def _decision_rule(self, ctx, cand):
        bundle = ctx["bundle"]
        sec = secondary_phrase(bundle.secondary_metric)
        op_word = "at or below" if bundle.secondary_operator in (chr(60) + "=", chr(60)) else "at or above"
        return (f"Switch if {self._primary_phrase(bundle)} and {sec} stays {op_word} "
                f"{float(bundle.secondary_limit_pct):g}% after both arms settle; keep the current version otherwise.")

    def _fits_deadline(self, ctx, cand, prices):
        result_date = prices.get("result_date")
        if not result_date:
            return None
        window = cand.extra.get("secondary_window_days") or 7
        from datetime import date, timedelta

        parts = [int(x) for x in ctx["bundle"].as_of.split("-")]
        settle = date(*parts) + timedelta(days=int(window))
        rp = [int(x) for x in result_date.split("-")]
        return date(*rp) >= settle
