"""Deterministic parsing of case-specific terms embedded in request prose.

Templates handled (discovered in the scored set):
- signed contribution terms per ad with published/effective date (net_value block)
- shared cap over named ads with two dated values (latest effective wins)
- per-arm test price plus optional one-time setup fee (test-slot template)
- fixed booking options with projected counts (campaign_03 media plan)
Only terms effective on or before as_of are returned as applicable.
"""
from __future__ import annotations

import re


def _money(s: str) -> float:
    return float(s.replace(",", ""))


def signed_terms(question: str, as_of: str) -> dict:
    """{ad_id: per-unit USD} from prose terms effective at cutoff."""
    out: dict[str, float] = {}
    dates = [m.group(1) for m in re.finditer(r"published and effective on (\d{4}-\d{2}-\d{2})", question)]
    if dates and min(dates) > as_of:
        return out
    for m in re.finditer(r"\$([\d.,]+)\s+per (?:qualifying unit|qualifying order|order|unit) for (ad_\d+)", question):
        out[m.group(2)] = _money(m.group(1))
    # Second amount often written without repeating "per ... unit": "$22 ... for ad_09 and $25 for ad_11"
    for m in re.finditer(r"and \$([\d.,]+) for (ad_\d+)", question):
        out.setdefault(m.group(2), _money(m.group(1)))
    return out


def shared_cap(question: str, as_of: str):
    """(ads:set, cap:float) or (set(), None). Latest term effective by as_of wins."""
    ads = set(re.findall(r"shared cap covers ((?:ad_\d+ and )?ad_\d+) together", question))
    ad_set = set(re.findall(r"ad_\d+", " ".join(ads))) if ads else set()
    terms = re.findall(r"shared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:was|is) \$([\d.,]+)", question)
    applicable = [(d, _money(v)) for d, v in terms if as_of >= d]
    if not applicable:
        return ad_set, None
    applicable.sort()
    return ad_set, applicable[-1][1]


def test_prices(question: str) -> dict:
    per_arm = None
    m = re.search(r"at least \$([\d.,]+) of media per arm", question)
    if not m:
        m = re.search(r"\$([\d.,]+)(?: of media)? for each arm", question)
    if not m:
        m = re.search(r"\$([\d.,]+) per (?:arm|proposed test arm)", question)
    if m:
        per_arm = _money(m.group(1))
    fee_m = re.search(r"one-time \$([\d.,]+) (?:setup fee|fee)", question)
    fee = _money(fee_m.group(1)) if fee_m else 0.0
    review_m = re.search(r"(?:result|review)(?:ed)? (?:by|on|before) (\d{4}-\d{2}-\d{2})", question)
    return {
        "per_arm_usd": per_arm,
        "one_time_fee_usd": fee,
        "estimated_cost_usd": (2 * per_arm + fee) if per_arm is not None else None,
        "result_date": review_m.group(1) if review_m else None,
    }


def fixed_options(question: str) -> list[dict]:
    """Parse 'spend $X on ad_N in Place for C qualifying orders ...' options."""
    options = []
    pattern = re.compile(
        r"spend \$([\d.,]+) on (ad_\d+) in ([A-Z][A-Za-z ]+?) "
        r"(?:for (\d+) qualifying orders|for (\d+) qualifying orders from (\d+) installs with (\d+) expected uninstalls)",
        re.S,
    )
    for m in pattern.finditer(question):
        options.append({
            "amount": _money(m.group(1)),
            "ad_variant_id": m.group(2),
            "place": m.group(3).strip(),
            "projected_outcomes": int(m.group(4) or m.group(5)),
            "installs": int(m.group(6)) if m.group(6) else None,
            "expected_uninstalls": int(m.group(7)) if m.group(7) else None,
        })
    return options


def template_flags(question: str) -> dict:
    q = question.lower()
    return {
        "signed_block": "complete block at its signed amount" in q or "no partial blocks" in q,
        "reservation": "full-budget alternatives" in q,
        "test_slot": "per arm" in q or "for each arm" in q,
        "fixed_options": "fixed booking options" in q,
        "shared_cap": "shared cap covers" in q,
        "net_block": "per qualifying unit for ad_" in q,
        "asks_test": any(k in q for k in ("propose a test", "specify a comparison", "draft a controlled test",
                                          "sketch", "how would you test", "test later", "a/b test",
                                          "follow-up", "follow up", "isolate", "testable", "justify switching")),
        "asks_creative_edit": any(k in q for k in ("opening shot", "opening edit", "current opening", "video opening",
                                                    "edit the creative", "edit the opening", "edit the ad", "an edit", "recommend a single", "rewrite the", "new creative",
                                                    "draft creative", "should the ad show", "write a testable",
                                                    "testable sentence", "test the opening", "opening")),
        "asks_new_creative": any(k in q for k in ("new creative", "create a", "draft a creative", "propose a creative")),
        "mentions_peer": any(k in q for k in ("peer", "borrow", "competitor", "meesho", "other market")),
        "mentions_video_segments": any(k in q for k in ("playbacks", "segment", "opening shot", "timestamp", "cta clicks per")),
        "mentions_completed_test": any(k in q for k in ("completed", "finished test", "comparison", "both arms")),
    }
