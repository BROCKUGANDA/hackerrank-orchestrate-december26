"""Brief and request interpretation: objective semantics + parsed terms."""
from __future__ import annotations

import re

from code import questions as Q
from code.agent.base import Component
from code.models.decisions import Finding


class BriefAnalyst(Component):
    name = "brief_analyst"

    def run(self, ctx: dict) -> Finding:
        bundle = ctx["bundle"]
        req = bundle.request
        signed = Q.signed_terms(req.get("question") or "", bundle.as_of)
        shared_ads, shared_cap = Q.shared_cap(req.get("question") or "", bundle.as_of)
        prices = Q.test_prices(req.get("question") or "")
        flags = Q.template_flags(req.get("question") or "")
        # Reservation terms live in ad-limit reason text (parsed later per candidate).
        finding = Finding(
            component=self.name,
            summary=f"objective={bundle.objective} event={bundle.success_event}",
            evidence_ids=[bundle.case_id],
            data={
                "signed_terms": signed,
                "shared_cap_ads": sorted(shared_ads),
                "shared_cap_usd": shared_cap,
                "test_prices": prices,
                "flags": flags,
                "brief_excerpt": bundle.brief_text[:400],
            },
        )
        ctx["brief"] = finding.data
        return finding


def outcome_phrase(success_event: str) -> str:
    words = [w for w in success_event.split("_") if w not in ("eligible", "first", "new")]
    return " ".join(words) if words else success_event


def secondary_phrase(metric: str) -> str:
    return metric.replace("_rate", "").replace("_share", " share").replace("_", " ")
