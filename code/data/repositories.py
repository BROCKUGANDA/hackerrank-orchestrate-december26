"""Reusable retrieval tools. Every function returns structured records with
source identifiers; temporal filtering is applied here and nowhere bypassed."""
from __future__ import annotations

from pathlib import Path

from code.data import temporal_filter as tf
from code.data.database_registry import DatabaseRegistry


class Repositories:
    def __init__(self, reg: DatabaseRegistry, dataset_dir: Path):
        self.reg = reg
        self.dataset_dir = Path(dataset_dir)

    # --- request / brief / scopes -------------------------------------------------
    def request(self, case_id: str, requests: list[dict]) -> dict | None:
        return next((r for r in requests if r["case_id"] == case_id), None)

    def brief(self, campaign_id: str) -> str:
        return self.reg.briefs.get(campaign_id, "")

    def case_scopes(self, case_id: str) -> list[dict]:
        return sorted(self.reg.scopes_by_case.get(case_id, []), key=lambda s: s["scope_id"])

    def eligible_scopes(self, case_id: str) -> list[dict]:
        return [s for s in self.case_scopes(case_id) if s.get("eligible") == 1]

    # --- ads / deliveries -----------------------------------------------------------
    def ad(self, ad_id: str) -> dict | None:
        return self.reg.ads_by_id.get(ad_id)

    def is_peer_ad(self, ad_id: str) -> bool:
        ad = self.ad(ad_id)
        return bool(ad and ad.get("ad_source") == "peer")

    def campaign_ads(self, campaign_id: str) -> list[dict]:
        return [
            a
            for a in self.reg.ads
            if a.get("campaign_id") == campaign_id and a.get("ad_source") == "campaign"
        ]

    def peer_ads(self, campaign_id: str) -> list[dict]:
        return [
            a
            for a in self.reg.ads
            if a.get("campaign_id") == campaign_id and a.get("ad_source") == "peer"
        ]

    def deliveries_for_scope(self, scope_id: str) -> list[dict]:
        return sorted(
            self.reg.deliveries_by_scope.get(scope_id, []), key=lambda d: d["delivery_id"]
        )

    def media_path(self, ad_id: str) -> Path | None:
        ad = self.ad(ad_id)
        if not ad or not ad.get("media_path"):
            return None
        p = self.dataset_dir / ad["media_path"]
        return p if p.exists() else None

    # --- reports (temporal) ---------------------------------------------------------
    def outcome_report_asof(self, delivery_id: str, event: str, as_of: str) -> dict | None:
        rows = self.reg.outcomes_by_delivery.get(delivery_id, {}).get(event, [])
        return tf.latest_report(rows, as_of, "count")

    def secondary_report_asof(
        self, delivery_id: str, metric: str, as_of: str
    ) -> dict | None:
        rows = self.reg.secondary_by_delivery.get(delivery_id, {}).get(metric, [])
        return tf.latest_report(rows, as_of, "numerator")

    def funnel_asof(self, delivery_id: str, as_of: str) -> dict[str, dict | None]:
        """Latest-as-of row per event for one delivery (all funnel stages)."""
        out: dict[str, dict | None] = {}
        for event, rows in self.reg.outcomes_by_delivery.get(delivery_id, {}).items():
            out[event] = tf.latest_report(rows, as_of, "count")
        return out

    # --- limits ----------------------------------------------------------------------
    def ad_limit_asof(self, scope_id: str, ad_id: str, as_of: str) -> dict | None:
        rows = self.reg.limits_by_pair.get((scope_id, ad_id), [])
        return tf.applicable_ad_limit(rows, as_of)

    # --- completed comparisons ---------------------------------------------------------
    def ab_comparisons_for_deliveries(
        self, delivery_ids: set[str], as_of: str
    ) -> list[dict]:
        """Comparisons whose arm deliveries are all in the case and reported by cutoff."""
        found: dict[str, list[dict]] = {}
        for did in delivery_ids:
            for row in self.reg.ab_by_delivery.get(did, []):
                if row.get("reported_on") and row["reported_on"] <= as_of:
                    found.setdefault(row["comparison_id"], []).append(row)
        result = []
        for cid, rows in sorted(found.items()):
            all_rows = self.reg.ab_by_comparison[cid]
            if all(r["delivery_id"] in delivery_ids for r in all_rows):
                result.append({"comparison_id": cid, "rows": all_rows})
        return result

    # --- video segments ------------------------------------------------------------------
    def video_segments_asof(self, delivery_id: str, as_of: str) -> list[dict]:
        rows = self.reg.video_by_delivery.get(delivery_id, [])
        return sorted(
            [r for r in rows if r.get("reported_on") and r["reported_on"] <= as_of],
            key=lambda r: r["segment_start_ms"],
        )
