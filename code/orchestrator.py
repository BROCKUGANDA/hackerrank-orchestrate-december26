"""Central orchestration: the 22-step per-request protocol.

Deterministic layer owns retrieval, temporal filtering, metrics, eligibility,
optimization, reconciliation and serialization. The optional model layer
(when configured) may only annotate the trace; it can never override a
deterministic eligibility or budget check.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from code.agent.allocation_agent import AllocationAgent
from code.agent.brief_analyst import BriefAnalyst, outcome_phrase, secondary_phrase
from code.agent.creative_analyst import CreativeAnalyst
from code.agent.decision_auditor import DecisionAuditor
from code.agent.evidence_analyst import EvidenceAnalyst
from code.agent.experiment_analyst import ExperimentAnalyst
from code.agent.performance_analyst import PerformanceAnalyst
from code.creative.asset_registry import AssetRegistry
from code.data.evidence_retriever import build_bundle
from code.data.repositories import Repositories
from code.models.evidence import LedgerEntry

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def num(v):
    if v is None:
        return None
    r = round(float(v), 2)
    return r


def money(v):
    r = round(float(v), 2)
    return int(r) if float(r).is_integer() else r


def fmt_date(iso: str) -> str:
    try:
        y, m, d = (int(x) for x in iso.split("-"))
        return f"{MONTHS[m - 1]} {d}"
    except Exception:
        return iso or ""


def delivery_num(delivery_id: str) -> int:
    m = re.search(r"(\d+)$", delivery_id or "")
    return int(m.group(1)) if m else 0


class Orchestrator:
    def __init__(self, repo: Repositories, asset_registry: AssetRegistry, model_client=None):
        self.repo = repo
        self.asset_registry = asset_registry
        self.model_client = model_client
        self.brief = BriefAnalyst()
        self.evidence = EvidenceAnalyst()
        self.performance = PerformanceAnalyst()
        self.allocation = AllocationAgent()
        self.auditor = DecisionAuditor()
        self.creative = CreativeAnalyst()
        self.experiment = ExperimentAnalyst()

    def run_case(self, request: dict) -> tuple[dict, dict]:
        bundle = build_bundle(self.repo, request)
        ctx: dict = {"bundle": bundle, "repo": self.repo, "asset_registry": self.asset_registry,
                     "model_client": self.model_client}
        findings = []
        findings.append(self.brief.run(ctx))
        findings.append(self.evidence.run(ctx))
        findings.append(self.performance.run(ctx))
        findings.append(self.allocation.run(ctx))
        allocs, audit_finding = self.auditor.audit(ctx, ctx["allocations"])
        ctx["allocations"] = allocs
        findings.append(audit_finding)
        findings.append(self.creative.run(ctx))
        findings.append(self.experiment.run(ctx))
        model_note = self._model_review(ctx)
        row = self._serialize(ctx)
        trace = self._trace(ctx, findings, model_note)
        return row, trace

    def _model_review(self, ctx):
        """Optional annotation only. Disabled by default; never overrides."""
        if self.model_client is None or not self.model_client.enabled:
            return {"status": "disabled_no_credentials"}
        bundle = ctx["bundle"]
        payload = {
            "objective": bundle.objective,
            "budget_usd": bundle.budget_usd,
            "allocations": ctx.get("allocations"),
            "flags": ctx.get("brief", {}).get("flags"),
        }
        out = self.model_client.complete_json(
            "You audit a marketing budget decision. Reply with JSON {note: str}. "
            "Do not change allocations.", payload)
        return {"status": "ok" if out else "failed", "note": (out or {}).get("note")}

    # --- serialization ---------------------------------------------------------
    def _ordered_candidates(self, ctx):
        def key(c):
            return min((delivery_num(d["delivery_id"]) for d in c.deliveries), default=10**9)
        return sorted(ctx["candidates"], key=key)

    def _metric_entry(self, cand):
        p = cand.primary
        s = cand.secondary
        primary = {"name": p.name, "unit": p.unit,
                   "value": (int(p.value) if p.unit == "count" and p.value is not None else num(p.value)),
                   "status": p.status}
        secondary = {"name": s.name, "unit": s.unit, "value": num(s.value), "status": s.status,
                     "limit": num(cand.secondary_limit), "operator": cand.secondary_operator,
                     "meets_limit": cand.meets_limit}
        if s.status == "confirmed" and s.numerator is not None:
            secondary["numerator"] = s.numerator
            secondary["denominator"] = s.denominator
        return {
            "ad_variant_id": cand.ad_variant_id,
            "scope": {"scope_id": cand.scope_id},
            "spend_usd": money(cand.spend_usd),
            "qualifying_outcomes": cand.qualifying_outcomes,
            "primary": primary,
            "secondary": secondary,
        }

    def _serialize(self, ctx):
        bundle = ctx["bundle"]
        allocs = []
        for a in ctx["allocations"]:
            allocs.append({"ad_variant_id": a["ad_variant_id"],
                           "scope": {"scope_id": a["scope"]["scope_id"]},
                           "allocation_usd": money(a["allocation_usd"])})
        total = round(sum(float(a["allocation_usd"]) for a in allocs), 2)
        unalloc = money(round(bundle.budget_usd - total, 2))
        metrics = [self._metric_entry(c) for c in self._ordered_candidates(ctx)]
        comps = []
        for c in ctx.get("comparisons", []):
            entry = {k: v for k, v in c.items() if not k.startswith("_")}
            comps.append(entry)
        row = {
            "case_id": bundle.case_id,
            "allocations_json": allocs,
            "unallocated_budget_usd": unalloc,
            "decision_metrics_json": metrics,
            "creative_recommendations_json": ctx.get("creative_recommendations", []),
            "comparisons_json": comps,
            "evidence_refs_json": self._evidence_refs(ctx, allocs),
            "rationale": self._rationale(ctx, allocs, unalloc),
        }
        return row

    def _evidence_refs(self, ctx, allocs):
        bundle = ctx["bundle"]
        refs: list[dict] = []
        seen: set[str] = set()

        def add(source_id, detail):
            if source_id and source_id not in seen:
                seen.add(source_id)
                refs.append({"source_id": source_id, "detail": detail})

        req = bundle.request
        if bundle.objective == "net_value":
            first = f"Maximize net value from {bundle.success_event.replace('_', ' ')}. "
        elif bundle.objective == "max_confirmed_outcomes":
            first = f"Maximize confirmed results for {bundle.success_event.replace('_', ' ')}. "
        else:
            first = f"Lower cost per {bundle.success_event}. "
        add(bundle.case_id, first + f"The budget is ${float(bundle.budget_usd):g} and the evidence cutoff is {fmt_date(bundle.as_of)}.")
        prices = ctx.get("brief", {}).get("test_prices") or {}
        if prices.get("per_arm_usd") is not None:
            refs[0]["detail"] = (f"${float(bundle.budget_usd):g} budget, ${prices['per_arm_usd']:g} per proposed test arm, "
                                 f"and {float(bundle.secondary_limit_pct):g}% {secondary_phrase(bundle.secondary_metric)} limit")
        ordered = self._ordered_candidates(ctx)
        funded_keys_pre = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocs}
        for cand in ordered:
            sec = cand.extra.get("secondary", {})
            for rid in cand.outcome_report_ids:
                if cand.qualifying_outcomes is not None:
                    detail = f"{cand.ad_variant_id} produced {cand.qualifying_outcomes} qualifying outcomes in {cand.scope.get('region')}."
                elif cand.outcome_status == "pending":
                    detail = f"{cand.ad_variant_id} outcome is pending. Expected {fmt_date(cand.outcome_settles_on or '')}."
                else:
                    detail = f"No usable {cand.ad_variant_id} outcome at the cutoff."
                add(rid, detail)
            for rid in sec.get("report_ids", []):
                if sec.get("status") == "confirmed":
                    detail = f"{cand.ad_variant_id} had {sec.get('numerator')} of {sec.get('denominator')} on the protected metric."
                elif sec.get("status") == "pending":
                    detail = f"{cand.ad_variant_id} protected metric is pending. Expected {fmt_date(sec.get('settles_on') or '')}."
                elif sec.get("status") == "partial_window":
                    detail = f"{cand.ad_variant_id} protected metric is partially observed ({sec.get('numerator')} of {sec.get('denominator')} settled)."
                else:
                    detail = f"No usable {cand.ad_variant_id} protected-metric report at the cutoff."
                add(rid, detail)
            if cand.ad_limit_id:
                add(cand.ad_limit_id, f"Signed cap ${float(cand.ad_cap_usd):g} for {cand.ad_variant_id} in {cand.scope.get('region')}.")
                binding = (cand.cap_usd == cand.ad_cap_usd)
                if (cand.ad_variant_id, cand.scope_id) in funded_keys_pre or cand.ad_cap_usd == 0 or binding:
                    ad_row = self.repo.ad(cand.ad_variant_id)
                    add(cand.ad_variant_id, ((ad_row.get("ad_copy") or "Creative for this candidate.")[:160] if ad_row else "Creative for this candidate."))
        for scope in bundle.eligible_scopes:
            cap = scope.get("max_spend_usd")
            cap_txt = f"Spend cap ${cap:g}." if cap is not None else "No scope spend cap stated."
            add(scope["scope_id"], f"Eligible placement in {scope.get('region')}. {cap_txt}")
        funded_keys = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocs}
        # Delivery refs: funded candidates plus completed-comparison arms.
        # Rule fitted on the 37 worked samples (funded|AB: P=0.95/R=0.78;
        # broader decisive-inclusion rules scored worse F1). Outcome and
        # secondary refs cover every candidate regardless.
        ab_delivery_ids = set()
        for comp in ctx.get("comparisons", []):
            for rid in comp.get("_evidence_ids", []):
                if rid.startswith("delivery"):
                    ab_delivery_ids.add(rid)
        for cand in ordered:
            for d in cand.deliveries:
                if (cand.ad_variant_id, cand.scope_id) in funded_keys or d["delivery_id"] in ab_delivery_ids:
                    add(d["delivery_id"], f"{cand.ad_variant_id} spent ${float(d.get('spend_usd') or 0):g} in the {scope_region(bundle, cand.scope_id)} delivery cohort.")
            if cand.ad_limit_id and (cand.ad_variant_id, cand.scope_id) in funded_keys:
                add(cand.ad_limit_id, f"Signed cap ${float(cand.ad_cap_usd):g} for {cand.ad_variant_id} in {cand.scope.get('region')}.")
        # ad refs for completed-comparison arms and peer creative
        for comp in ctx.get("comparisons", []):
            if comp.get("status") == "analyzed":
                ids = comp.get("_evidence_ids", [])
                for cand in ordered:
                    if any(d["delivery_id"] in ids for d in cand.deliveries):
                        ad = self.repo.ad(cand.ad_variant_id)
                        add(cand.ad_variant_id, (ad.get("ad_copy") or "Comparison arm creative.")[:160] if ad else "Comparison arm creative.")
        peer_ctx = (ctx.get("creative_context") or {}).get("peer") or {}
        if peer_ctx.get("ad_id"):
            add(peer_ctx["ad_id"], f"Peer creative behind the borrowed incentive: {(peer_ctx.get('copy') or '')[:140]}")
        for comp in ctx.get("comparisons", []):
            if comp.get("comparison_id"):
                add(comp["comparison_id"], "Completed comparison covering the funded deliveries.")
            for rid in comp.get("_evidence_ids", []):
                if rid.startswith("video-segment"):
                    add(rid, "Video segment engagement behind the opening recommendation.")
        for rec in ctx.get("creative_recommendations", []):
            sid = rec.get("source_id")
            if sid and sid not in seen:
                ad = self.repo.ad(sid) if sid.startswith("ad_") else None
                detail = (ad.get("ad_copy") or "Creative source.")[:160] if ad else "Creative evidence for the recommendation."
                add(sid, detail)
        vo = (ctx.get("creative_context") or {}).get("video_opening") or {}
        if vo.get("opening"):
            add(vo["opening"]["segment_report_id"], "Opening segment engagement for the current video opening.")
            ad_row = self.repo.ad(vo.get("ad_variant_id") or "")
            if ad_row:
                add(ad_row["ad_id"], (ad_row.get("ad_copy") or "Video creative.")[:160])
        return refs

    def _rationale(self, ctx, allocs, unalloc):
        bundle = ctx["bundle"]
        by_key = {(c.ad_variant_id, c.scope_id): c for c in ctx["candidates"]}
        sentences: list[str] = []
        limit = float(bundle.secondary_limit_pct)
        op = bundle.secondary_operator
        op_word = "at or below" if op in (chr(60) + "=", chr(60)) else "at or above"
        if allocs:
            descs = []
            for a in allocs:
                cand = by_key.get((a["ad_variant_id"], a["scope"]["scope_id"]))
                region = bundle_region(bundle, a["scope"]["scope_id"])
                if cand is not None and cand.primary is not None and cand.primary.value is not None:
                    if cand.primary.unit == "USD" and bundle.objective == "cost_per_outcome":
                        pv = f"at ${float(cand.primary.value):.2f} per qualifying outcome"
                    elif cand.primary.unit == "count":
                        pv = f"with {int(cand.primary.value)} qualifying outcomes"
                    else:
                        pv = f"with net value ${float(cand.primary.value):,.2f}"
                    descs.append(f"{a['ad_variant_id']} in {region} (${money(a['allocation_usd']):,}, {pv})")
                else:
                    descs.append(f"{a['ad_variant_id']} in {region} (${money(a['allocation_usd']):,})")
            sentences.append("Fund " + "; ".join(descs) + ".")
            # best excluded alternative reason
            funded_keys = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocs}
            others = [c for c in ctx["candidates"] if (c.ad_variant_id, c.scope_id) not in funded_keys]
            reason = _exclusion_reason(ctx, others, bundle)
            if reason:
                sentences.append(reason)
        else:
            sentences.append("Hold the spend: no eligible candidate has a settled primary result that also satisfies the protected metric at the cutoff.")
            others = list(ctx["candidates"])
            reason = _exclusion_reason(ctx, others, bundle)
            if reason:
                sentences.append(reason)
        if unalloc:
            sentences.append(f"Leave ${money(unalloc):,} unallocated because the remaining eligible caps and settled evidence do not support further rollout today.")
        revisit = _revisit_sentence(ctx, bundle)
        if revisit:
            sentences.append(revisit)
        comps = ctx.get("comparisons", [])
        proposed = [c for c in comps if c.get("status") == "proposed"]
        if proposed:
            sentences.append("Run the proposed test before changing the creative conclusion: " + proposed[0].get("decision_rule", "")[:180])
        return " ".join(sentences)[:1200]

    def _trace(self, ctx, findings, model_note):
        bundle = ctx["bundle"]
        cand_traces = []
        for c in self._ordered_candidates(ctx):
            cand_traces.append({
                "ad_variant_id": c.ad_variant_id,
                "scope_id": c.scope_id,
                "region": c.scope.get("region"),
                "spend_usd": c.spend_usd,
                "qualifying_outcomes": c.qualifying_outcomes,
                "outcome_status": c.outcome_status,
                "primary": {"name": c.primary.name, "value": c.primary.value,
                            "unit": c.primary.unit, "status": c.primary.status} if c.primary else None,
                "secondary": {"name": c.secondary.name, "value": c.secondary.value,
                              "status": c.secondary.status, "meets_limit": c.meets_limit,
                              "numerator": c.secondary.numerator, "denominator": c.secondary.denominator} if c.secondary else None,
                "scope_cap_usd": c.scope_cap_usd,
                "ad_cap_usd": c.ad_cap_usd,
                "fundable": c.fundable,
                "confidence": c.confidence.get("level"),
                "delivery_ids": [d["delivery_id"] for d in c.deliveries],
                "outcome_report_ids": c.outcome_report_ids,
                "extra": {k: v for k, v in c.extra.items() if k not in ("secondary", "funnel")},
            })
        return {
            "case_id": bundle.case_id,
            "campaign_id": bundle.campaign_id,
            "as_of": bundle.as_of,
            "decision_deadline": bundle.decision_deadline,
            "objective": bundle.objective,
            "allocation_mode": ctx.get("allocation_mode"),
            "steps": [{"component": f.component, "summary": f.summary,
                       "evidence_ids": f.evidence_ids, "data": f.data} for f in findings],
            "candidates": cand_traces,
            "allocations": ctx.get("allocations"),
            "comparisons": ctx.get("comparisons"),
            "creative_recommendations": ctx.get("creative_recommendations"),
            "creative_context": ctx.get("creative_context"),
            "audit": (findings[4].data if len(findings) > 4 else {}),
            "model_review": model_note,
            "evidence_completeness": bundle.completeness,
        }


def scope_region(bundle, scope_id):
    for s in bundle.scopes:
        if s["scope_id"] == scope_id:
            return s.get("region") or scope_id
    return scope_id


bundle_region = scope_region


def _exclusion_reason(ctx, others, bundle):
    """One sentence explaining the strongest excluded alternative."""
    limit = float(bundle.secondary_limit_pct)
    op_word = "at or below" if bundle.secondary_operator in (chr(60) + "=", chr(60)) else "at or above"
    # cheapest / highest-volume excluded candidate with a settled primary
    settled = [c for c in others if c.primary is not None and c.primary.value is not None]
    if settled:
        if bundle.objective == "cost_per_outcome":
            best = min(settled, key=lambda c: float(c.primary.value))
        elif bundle.objective == "net_value":
            best = max(settled, key=lambda c: float(c.primary.value))
        else:
            best = max(settled, key=lambda c: float(c.primary.value))
        if best.secondary is not None and best.meets_limit is False:
            return (f"{best.ad_variant_id} in {best.scope.get('region')} looks attractive on the primary metric "
                    f"but its {secondary_phrase(bundle.secondary_metric)} is {float(best.secondary.value):.2f}% "
                    f"against the {op_word} {limit:g}% limit, so it stays unfunded.")
        if best.secondary is not None and best.secondary.status == "pending":
            return (f"{best.ad_variant_id} in {best.scope.get('region')} cannot be booked today because its "
                    f"protected metric is pending (expected {fmt_date(best.secondary.settles_on or '')}).")
    pending = [c for c in others if c.secondary is not None and c.secondary.status == "pending"]
    if pending:
        p = pending[0]
        return (f"{p.ad_variant_id} in {p.scope.get('region')} is not booked because its protected metric "
                f"is pending (expected {fmt_date(p.secondary.settles_on or '')}).")
    zero_cap = [c for c in others if c.scope_cap_usd is not None and 0 >= c.scope_cap_usd]
    if zero_cap:
        z = zero_cap[0]
        return f"The {z.scope.get('region')} scope carries a $0 cap, so it cannot take spend today."
    return ""


def _revisit_sentence(ctx, bundle):
    deadline = bundle.decision_deadline or "9999-12-31"
    best = None
    for c in ctx["candidates"]:
        sec = c.extra.get("secondary", {})
        settles = sec.get("settles_on")
        if c.secondary is not None and c.secondary.status == "pending" and settles and deadline >= settles and not c.fundable:
            if best is None or best[1] > settles:
                best = (c, settles)
    if best is None:
        return ""
    cand, settles = best
    return (f"Revisit {cand.ad_variant_id} in {cand.scope.get('region')} once its {fmt_date(settles)} "
            f"report lands, before the {fmt_date(deadline)} deadline, and fund it only if it meets the limit.")
