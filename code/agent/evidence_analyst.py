"""Evidence analyst: builds ad x scope candidates with temporal evidence."""
from __future__ import annotations

import re
from collections import defaultdict

from code.agent.base import Component
from code.data import temporal_filter as tf
from code.models.decisions import Candidate, Finding
from code.models.evidence import LedgerEntry


def _contribution_from_reason(reason: str | None):
    if not reason:
        return None
    m = re.search(r"[Cc]ontribution is \$([\d.,]+) per qualifying order", reason)
    if m:
        return float(m.group(1).replace(",", ""))
    m = re.search(r"contribution \$([\d.,]+) before incentive", reason)
    return float(m.group(1).replace(",", "")) if m else None


class EvidenceAnalyst(Component):
    name = "evidence_analyst"

    def run(self, ctx: dict) -> Finding:
        bundle = ctx["bundle"]
        repo = ctx["repo"]
        candidates: list[Candidate] = []
        for scope in bundle.eligible_scopes:
            by_ad: dict[str, list[dict]] = defaultdict(list)
            for d in bundle.deliveries.get(scope["scope_id"], []):
                by_ad[d["ad_id"]].append(d)
            for ad_id in sorted(by_ad):
                cand = self._candidate(repo, bundle, scope, ad_id, by_ad[ad_id], ctx)
                candidates.append(cand)
        ctx["candidates"] = candidates
        return Finding(self.name, f"{len(candidates)} eligible ad x scope candidates",
                       evidence_ids=[c.scope_id for c in candidates],
                       data={"candidate_count": len(candidates)})

    def _candidate(self, repo, bundle, scope, ad_id, deliveries, ctx) -> Candidate:
        as_of = bundle.as_of
        cand = Candidate(ad_variant_id=ad_id, scope_id=scope["scope_id"], scope=scope,
                         deliveries=deliveries, eligible_scope=True,
                         is_peer_ad=repo.is_peer_ad(ad_id))
        cand.spend_usd = round(sum(d.get("spend_usd") or 0.0 for d in deliveries), 2)
        cand.impressions = sum(d.get("impressions") or 0 for d in deliveries)
        cand.clicks = sum(d.get("clicks") or 0 for d in deliveries)
        cand.scope_cap_usd = scope.get("max_spend_usd")
        limit = repo.ad_limit_asof(scope["scope_id"], ad_id, as_of)
        if limit is not None:
            cand.ad_cap_usd = limit.get("max_spend_usd")
            cand.ad_limit_id = limit.get("limit_id")
            cand.ad_limit_reason = limit.get("reason")
        # warm outcome + secondary evidence (temporal)
        total_out = 0
        out_status = "confirmed"
        sec_num = sec_den = 0
        sec_status = "confirmed"
        sec_ids = []
        sec_settles = None
        any_sec = False
        for d in deliveries:
            did = d["delivery_id"]
            orow = repo.outcome_report_asof(did, bundle.success_event, as_of)
            srow = repo.secondary_report_asof(did, bundle.secondary_metric, as_of)
            if orow is None:
                out_status = "unavailable"
            elif orow.get("count") is None:
                out_status = "pending" if out_status == "confirmed" else out_status
                cand.outcome_settles_on = orow.get("settles_on")
                cand.outcome_report_ids.append(orow["report_id"])
            else:
                total_out += orow["count"]
                cand.outcome_report_ids.append(orow["report_id"])
            if srow is not None:
                any_sec = True
                sec_ids.append(srow["report_id"])
                if srow.get("numerator") is None:
                    if sec_status == "confirmed":
                        sec_status = "pending"
                    sec_settles = srow.get("settles_on")
                    sec_den += srow.get("denominator") or 0
                elif sec_status == "confirmed":
                    sec_num += srow["numerator"]
                    sec_den += srow["denominator"]
                elif sec_status == "pending":
                    sec_status = "partial_window"
                    sec_num += srow["numerator"]
                    sec_den += srow["denominator"]
        cand.outcome_status = out_status
        cand.qualifying_outcomes = total_out if out_status == "confirmed" else None
        if not any_sec:
            sec_status = "unavailable"
        cand.extra["secondary"] = {
            "status": sec_status, "numerator": sec_num, "denominator": sec_den,
            "report_ids": sec_ids, "settles_on": sec_settles,
        }
        # unit value for net_value objectives
        req = bundle.request
        if bundle.objective == "net_value":
            signed = ctx.get("brief", {}).get("signed_terms", {})
            if ad_id in signed:
                cand.unit_value_usd = signed[ad_id]
            elif req.get("outcome_value_usd") is not None:
                cand.unit_value_usd = float(req["outcome_value_usd"])
            else:
                cand.unit_value_usd = _contribution_from_reason(cand.ad_limit_reason)
        # funnel context for traces
        cand.extra["funnel"] = [
            repo.reg.deliveries_by_id[d["delivery_id"]] for d in deliveries
        ]
        return cand
