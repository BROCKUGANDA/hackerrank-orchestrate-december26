"""Completed A/B comparison analysis: arms pooled from underlying counts."""
from __future__ import annotations

import re

from code.analytics import metrics as M
from code.data.repositories import Repositories


def arm_stats(repo: Repositories, delivery_ids, success_event, secondary_metric, as_of):
    spend = 0.0
    outcomes = 0
    out_status = "confirmed"
    out_ids = []
    num = den = 0
    sec_status = "confirmed"
    sec_ids = []
    sec_settles = None
    any_sec = False
    for did in delivery_ids:
        d = repo.reg.deliveries_by_id[did]
        spend += d.get("spend_usd") or 0.0
        orow = repo.outcome_report_asof(did, success_event, as_of)
        if orow is None:
            out_status = "unavailable"
        elif orow.get("count") is None:
            if out_status == "confirmed":
                out_status = "pending"
            out_ids.append(orow["report_id"])
        else:
            outcomes += orow["count"]
            out_ids.append(orow["report_id"])
        srow = repo.secondary_report_asof(did, secondary_metric, as_of)
        if srow is not None:
            any_sec = True
            sec_ids.append(srow["report_id"])
            if srow.get("numerator") is None:
                sec_status = "pending"
                sec_settles = srow.get("settles_on")
            elif sec_status == "confirmed":
                num += srow["numerator"]
                den += srow["denominator"]
    if not any_sec:
        sec_status = "unavailable"
    cpo = spend / outcomes if (out_status == "confirmed" and outcomes > 0) else None
    return {
        "spend_usd": spend,
        "outcomes": outcomes if out_status == "confirmed" else None,
        "outcome_status": out_status,
        "outcome_report_ids": out_ids,
        "cost_per_outcome": cpo,
        "secondary_numerator": num if sec_status == "confirmed" else None,
        "secondary_denominator": den if sec_status == "confirmed" else None,
        "secondary_rate": M.rate_pct(num, den) if sec_status == "confirmed" else None,
        "secondary_status": sec_status,
        "secondary_report_ids": sec_ids,
        "secondary_settles_on": sec_settles,
    }


def design_lists(rows) -> tuple[list[str], list[str]]:
    """Varied/held-fixed lists from design prose (conservative extraction)."""
    changed = " ".join(r.get("changed_element") or "" for r in rows)
    held_text = " ".join(r.get("held_fixed") or "" for r in rows)
    varied = []
    m = re.search(r"changed from ([^.;]+) to ([^.;]+)", changed, flags=re.I)
    if m:
        varied.append("changed from " + m.group(1).strip() + " to " + m.group(2).strip())
    else:
        m = re.search(r"attachment (?:changed|switched)[^.;]*", changed, flags=re.I)
        if m:
            varied.append(m.group(0).strip())
    if not varied:
        sents = [s.strip() for s in changed.split(".") if s.strip()]
        keep = [s for s in sents if "changed" in s.lower() or "instead" in s.lower() or "switched" in s.lower()]
        varied = keep[:1] or sents[-1:]
    held = []
    for kw in ("copy", "cta", "offer", "audience", "placement", "spend", "dates"):
        if kw in held_text.lower():
            held.append(kw)
    return varied, held or ["audience", "offer", "placement"]


def analyze(repo: Repositories, comparison: dict, success_event: str,
            secondary_metric: str, operator: str, limit_pct: float, as_of: str) -> dict:
    rows = comparison["rows"]
    arms: dict[str, list[str]] = {}
    for r in rows:
        arms.setdefault(r["arm_id"], []).append(r["delivery_id"])
    stats = {}
    for arm_id, dids in sorted(arms.items()):
        stats[arm_id] = arm_stats(repo, dids, success_event, secondary_metric, as_of)
    varied, held = design_lists(rows)
    sole_change = len(varied) == 1 and "changed from" in varied[0].lower()
    return {
        "comparison_id": comparison["comparison_id"],
        "arms": sorted(arms.keys()),
        "arm_deliveries": arms,
        "stats": stats,
        "varied": varied,
        "held_fixed": held,
        "isolates_single_element": bool(sole_change),
        "evidence_ids": [r["delivery_id"] for r in rows],
    }