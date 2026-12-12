"""Dataset-level quality probes (orphans, null overlaps, duplicates).

Run once per process; results land in traces so limitations are auditable.
Absence of a join target is treated as "no evidence", never as zero.
"""
from __future__ import annotations

from code.data.database_registry import DatabaseRegistry


def run_checks(reg: DatabaseRegistry, requests: list[dict]) -> dict:
    checks: dict[str, object] = {}
    case_ids = [r["case_id"] for r in requests]
    checks["request_rows"] = len(requests)
    checks["request_case_ids_unique"] = len(set(case_ids)) == len(case_ids)
    delivery_ids = set(reg.deliveries_by_id)
    checks["outcome_orphans"] = sum(
        1 for r in reg.outcome_reports if r["delivery_id"] not in delivery_ids
    )
    checks["secondary_orphans"] = sum(
        1 for r in reg.secondary_reports if r["delivery_id"] not in delivery_ids
    )
    checks["video_orphans"] = sum(
        1 for r in reg.video_segments if r["delivery_id"] not in delivery_ids
    )
    checks["ab_orphans"] = sum(
        1 for r in reg.ab_tests if r["delivery_id"] not in delivery_ids
    )
    checks["outcome_pending_rows"] = sum(
        1 for r in reg.outcome_reports if r.get("count") is None
    )
    checks["secondary_pending_rows"] = sum(
        1 for r in reg.secondary_reports if r.get("numerator") is None
    )
    checks["deliveries_without_secondary"] = len(delivery_ids) - len(
        reg.secondary_by_delivery
    )
    checks["scopes_without_deliveries"] = sum(
        1 for s in reg.case_scopes if s["scope_id"] not in reg.deliveries_by_scope
    )
    checks["peer_ads"] = sum(1 for a in reg.ads if a.get("ad_source") == "peer")
    checks["briefs_loaded"] = len(reg.briefs)
    return checks
