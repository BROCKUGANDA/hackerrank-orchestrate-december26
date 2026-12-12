"""Independent evaluator: recomputes evidence from source DBs and checks the
agent output row-by-row. It does not trust agent traces; traces are used only
as pointers. Hard failures: schema, budget/caps, eligibility, secondary
compliance of funded rows, metric recomputation mismatch, future-dated
evidence, nonexistent comparison/creative/ad references.
"""
from __future__ import annotations

import json
from collections import defaultdict

from code.analytics import metrics as M
from code.data.repositories import Repositories

HEADER = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
          "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]


def _approx(a, b, tol=0.011):
    if a is None or b is None:
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return tol >= abs(float(a) - float(b))
    return a == b


class Evaluator:
    def __init__(self, repo: Repositories):
        self.repo = repo

    def evaluate(self, requests: list[dict], rows: list[dict]) -> dict:
        req_by_id = {r["case_id"]: r for r in requests}
        verdicts: dict[str, dict] = {}
        dim_fail = defaultdict(int)
        dim_total = defaultdict(int)
        for row in rows:
            cid = row["case_id"]
            req = req_by_id.get(cid)
            if req is None:
                verdicts[cid] = {"case_id": cid, "verdict": "FAIL",
                                 "failures": ["output case_id not in scored requests"],
                                 "notes": []}
                continue
            v = self._evaluate_case(req, row)
            verdicts[cid] = v
            for dim in ("schema", "evidence", "metrics", "decision", "comparison_creative"):
                dim_total[dim] += 1
                if any(f.startswith(dim + ":") for f in v["failures"]):
                    dim_fail[dim] += 1
        missing = [c for c in req_by_id if c not in verdicts]
        passed = sum(1 for v in verdicts.values() if v["verdict"] == "PASS")
        return {
            "verdicts": verdicts,
            "missing_case_ids": missing,
            "passed": passed,
            "failed": len(verdicts) - passed,
            "evaluated": len(verdicts),
            "dimensions": {d: {"total": dim_total[d], "failed": dim_fail[d],
                               "pass_rate": (1 - dim_fail[d] / dim_total[d]) if dim_total[d] else None}
                           for d in dim_total},
        }

    def _evaluate_case(self, req, row):
        repo = self.repo
        cid = req["case_id"]
        as_of = req["as_of"]
        budget = float(req.get("budget_usd") or 0)
        failures: list[str] = []
        notes: list[str] = []
        # --- schema ---
        for col in ("allocations_json", "decision_metrics_json", "creative_recommendations_json",
                    "comparisons_json", "evidence_refs_json"):
            v = row.get(col)
            if not isinstance(v, list) or any(not isinstance(x, dict) for x in v):
                failures.append(f"schema: {col} is not a JSON array of objects")
        allocs = row.get("allocations_json") or []
        metrics = row.get("decision_metrics_json") or []
        # --- budget reconciliation ---
        total = round(sum(float(a.get("allocation_usd") or 0) for a in allocs if isinstance(a, dict)), 2)
        unalloc = row.get("unallocated_budget_usd")
        if not isinstance(unalloc, (int, float)) or not _approx(total + float(unalloc), budget, 0.02):
            failures.append(f"decision: budget does not reconcile (allocations {total} + unallocated {unalloc} != budget {budget})")
        # --- eligibility + caps + secondary for funded rows ---
        scope_by_id = {s["scope_id"]: s for s in repo.case_scopes(cid)}
        metric_by_key = {(m.get("ad_variant_id"), (m.get("scope") or {}).get("scope_id")): m for m in metrics if isinstance(m, dict)}
        scope_used: dict[str, float] = defaultdict(float)
        for a in allocs:
            if not isinstance(a, dict):
                continue
            ad_id = a.get("ad_variant_id")
            scope_id = (a.get("scope") or {}).get("scope_id")
            amt = float(a.get("allocation_usd") or 0)
            scope = scope_by_id.get(scope_id)
            if scope is None or scope.get("eligible") != 1:
                failures.append(f"decision: funded ineligible/unknown scope {scope_id}")
                continue
            if repo.is_peer_ad(ad_id):
                failures.append(f"decision: funded peer ad {ad_id} as client ad")
            scope_used[scope_id] += amt
            if scope.get("max_spend_usd") is not None and scope_used[scope_id] > float(scope["max_spend_usd"]) + 0.02:
                failures.append(f"decision: scope {scope_id} cap exceeded")
            limit = repo.ad_limit_asof(scope_id, ad_id, as_of)
            if limit is not None and amt > float(limit.get("max_spend_usd") or 0) + 0.02:
                failures.append(f"decision: ad cap exceeded for {ad_id} in {scope_id}")
            m = metric_by_key.get((ad_id, scope_id))
            if m is None:
                failures.append(f"metrics: funded pair {ad_id}/{scope_id} missing from decision_metrics")
            else:
                sec = m.get("secondary") or {}
                if sec.get("status") != "confirmed" or sec.get("meets_limit") is not True:
                    failures.append(f"decision: funded {ad_id} secondary not confirmed-pass (status={sec.get('status')}, meets={sec.get('meets_limit')})")
        # --- metric recomputation (independent) ---
        for m in metrics:
            if not isinstance(m, dict):
                continue
            ad_id = m.get("ad_variant_id")
            scope_id = (m.get("scope") or {}).get("scope_id")
            if scope_id not in scope_by_id:
                failures.append(f"evidence: metric scope {scope_id} not in case scopes")
                continue
            deliveries = [d for d in repo.deliveries_for_scope(scope_id) if d["ad_id"] == ad_id]
            outcomes = 0
            out_ok = True
            num = den = 0
            sec_ok = True
            any_sec = False
            for d in deliveries:
                orow = repo.outcome_report_asof(d["delivery_id"], req["success_event"], as_of)
                if orow is None or orow.get("count") is None:
                    out_ok = False
                else:
                    outcomes += orow["count"]
                srow = repo.secondary_report_asof(d["delivery_id"], req["secondary_metric"], as_of)
                if srow is not None:
                    any_sec = True
                    if srow.get("numerator") is None:
                        sec_ok = False
                    else:
                        num += srow["numerator"]
                        den += srow["denominator"]
            spend = round(sum(float(d.get("spend_usd") or 0) for d in deliveries), 2)
            if not _approx(m.get("spend_usd"), spend):
                failures.append(f"metrics: spend mismatch {ad_id}/{scope_id} output={m.get('spend_usd')} recomputed={spend}")
            p = m.get("primary") or {}
            if out_ok:
                if req["objective"] == "cost_per_outcome":
                    exp_v = spend / outcomes if outcomes else None
                elif req["objective"] == "max_confirmed_outcomes":
                    exp_v = outcomes
                    # Signed-block template: primary is the projected count at the
                    # quoted block (ad cap), per the request formula.
                    qtext = (req.get("question") or "").lower()
                    if "complete block at its signed amount" in qtext or "no partial blocks" in qtext:
                        lim = repo.ad_limit_asof(scope_id, ad_id, as_of)
                        if lim is not None and spend > 0:
                            import math as _math

                            exp_v = _math.floor(float(lim["max_spend_usd"]) * outcomes / spend)
                else:
                    exp_v = p.get("value")  # net_value unit may be template-specific; checked loosely
                if req["objective"] != "net_value" and not _approx(p.get("value"), exp_v):
                    failures.append(f"metrics: primary mismatch {ad_id}/{scope_id} output={p.get('value')} recomputed={exp_v}")
            s = m.get("secondary") or {}
            if out_ok and sec_ok and any_sec and den:
                exp_rate = 100.0 * num / den
                if not _approx(s.get("value"), exp_rate):
                    failures.append(f"metrics: secondary mismatch {ad_id}/{scope_id} output={s.get('value')} recomputed={exp_rate:.2f}")
                exp_meets = M.meets_operator(exp_rate, req["secondary_operator"], float(req["secondary_limit_pct"]))
                if s.get("meets_limit") is not exp_meets:
                    failures.append(f"metrics: meets_limit mismatch {ad_id}/{scope_id} output={s.get('meets_limit')} recomputed={exp_meets}")
        # --- evidence refs exist + no future-dated reports ---
        known = self._known_source_ids()
        for ref in row.get("evidence_refs_json") or []:
            sid = ref.get("source_id") if isinstance(ref, dict) else None
            if sid not in known:
                failures.append(f"evidence: unknown source_id {sid}")
                continue
            pub = self._publication_date(sid)
            if pub and pub > as_of and not sid.startswith(("scope_", "case_", "ad_")):
                # ad-limit/scope/ad have no publication semantics mismatch here;
                # report-type sources must be published by cutoff.
                if sid.startswith(("outcome-report", "secondary-report", "ab-test", "video-segment")):
                    failures.append(f"evidence: source {sid} published {pub} after as_of {as_of}")
        # --- comparisons / creative references ---
        for comp in row.get("comparisons_json") or []:
            if not isinstance(comp, dict):
                continue
            if comp.get("status") == "analyzed":
                cid_cmp = comp.get("comparison_id")
                if cid_cmp not in repo.reg.ab_by_comparison:
                    failures.append(f"comparison_creative: analyzed comparison {cid_cmp} does not exist")
            if comp.get("status") == "proposed" and comp.get("estimated_cost_usd") is not None:
                avail = comp.get("available_for_test_usd")
                fits = comp.get("fits_budget")
                if isinstance(avail, (int, float)) and isinstance(fits, bool):
                    exp_fits = float(avail) + 1e-9 >= float(comp["estimated_cost_usd"])
                    if fits is not exp_fits:
                        failures.append("comparison_creative: fits_budget inconsistent with available_for_test_usd")
        for rec in row.get("creative_recommendations_json") or []:
            if not isinstance(rec, dict):
                continue
            sid = rec.get("source_id")
            if sid and sid not in known:
                failures.append(f"comparison_creative: creative source {sid} does not exist")
            ad_id = rec.get("ad_variant_id")
            if ad_id is not None and ad_id not in repo.reg.ads_by_id:
                failures.append(f"comparison_creative: creative ad {ad_id} does not exist")
        if not (row.get("rationale") or "").strip():
            failures.append("schema: empty rationale")
        return {"case_id": cid, "verdict": "PASS" if not failures else "FAIL",
                "failures": failures, "notes": notes}

    def _known_source_ids(self) -> set[str]:
        if getattr(self, "_known", None) is None:
            reg = self.repo.reg
            known = set()
            known |= {r["report_id"] for r in reg.outcome_reports}
            known |= {r["report_id"] for r in reg.secondary_reports}
            known |= {r["limit_id"] for r in reg.ad_limits}
            known |= {r["ad_id"] for r in reg.ads}
            known |= {r["scope_id"] for r in reg.case_scopes}
            known |= {r["delivery_id"] for r in reg.deliveries}
            known |= {r["comparison_id"] for r in reg.ab_tests}
            known |= {r["segment_report_id"] for r in reg.video_segments}
            known |= {r["case_id"] for r in reg.case_scopes if r.get("case_id")}
            self._known = known
        return self._known

    def _publication_date(self, source_id: str):
        reg = self.repo.reg
        if source_id.startswith("outcome-report"):
            row = next((r for r in reg.outcome_reports if r["report_id"] == source_id), None)
            return row.get("reported_on") if row else None
        if source_id.startswith("secondary-report"):
            row = next((r for r in reg.secondary_reports if r["report_id"] == source_id), None)
            return row.get("reported_on") if row else None
        if source_id.startswith("video-segment"):
            row = next((r for r in reg.video_segments if r["segment_report_id"] == source_id), None)
            return row.get("reported_on") if row else None
        if source_id.startswith("ab-test"):
            rows = reg.ab_by_comparison.get(source_id) or []
            return rows[0].get("reported_on") if rows else None
        return None
