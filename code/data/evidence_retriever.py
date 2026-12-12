"""Builds the per-case evidence bundle (request, brief, scopes, deliveries)."""
from __future__ import annotations

from code.data.repositories import Repositories
from code.models.evidence import EvidenceBundle, LedgerEntry


def build_bundle(repo: Repositories, request: dict) -> EvidenceBundle:
    case_id = request["case_id"]
    bundle = EvidenceBundle(
        case_id=case_id,
        request=request,
        brief_text=repo.brief(request["campaign_id"]),
        campaign_id=request["campaign_id"],
        objective=request["objective"],
        success_event=request["success_event"],
        secondary_metric=request["secondary_metric"],
        secondary_operator=request["secondary_operator"],
        secondary_limit_pct=request.get("secondary_limit_pct"),
        as_of=request["as_of"],
        decision_deadline=request.get("decision_deadline") or "",
        budget_usd=float(request.get("budget_usd") or 0.0),
    )
    bundle.scopes = repo.case_scopes(case_id)
    bundle.eligible_scopes = repo.eligible_scopes(case_id)
    for s in bundle.eligible_scopes:
        bundle.deliveries[s["scope_id"]] = repo.deliveries_for_scope(s["scope_id"])
    bundle.add(LedgerEntry("request", case_id, case_id,
                           "Budget, cutoff, objective and secondary limit for this decision."))
    if bundle.brief_text:
        bundle.add(LedgerEntry("brief", bundle.campaign_id, case_id,
                               "Campaign goal, qualifying outcome and success criteria."))
    for s in bundle.scopes:
        cap_txt = f"Spend cap ${s['max_spend_usd']:g}." if s.get("max_spend_usd") is not None else "No scope spend cap stated."
        bundle.add(LedgerEntry("scope", s["scope_id"], case_id,
                               f"{'Eligible' if s.get('eligible') == 1 else 'Ineligible'} placement in {s.get('region')}. {cap_txt}",
                               scope_id=s["scope_id"]))
    bundle.completeness = {
        "scopes_total": len(bundle.scopes),
        "scopes_eligible": len(bundle.eligible_scopes),
        "deliveries_in_eligible_scopes": sum(len(v) for v in bundle.deliveries.values()),
        "brief_found": bool(bundle.brief_text),
    }
    return bundle
