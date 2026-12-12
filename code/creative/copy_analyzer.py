"""Ad copy analysis: sentences, CTA, offer/incentive phrases."""
from __future__ import annotations

import re

INCENTIVE_WORDS = (
    "free delivery", "free shipping", "discount", "gift", "limited-time",
    "limited time", "first-order", "first order", "save ", "off ",
)

CTA_HINTS = (
    "install now", "shop now", "order now", "download", "get started",
    "try now", "book now", "sign up", "learn more", "subscribe", "buy now",
)


def sentences(copy):
    if not copy:
        return []
    return [s.strip() for s in re.split(r"[.!?]+\s+", copy.strip()) if s.strip()]


def incentive_phrases(copy):
    if not copy:
        return []
    low = copy.lower()
    found = []
    for w in INCENTIVE_WORDS:
        if w in low and w not in found:
            found.append(w)
    return found


def cta_hint(copy, cta_label):
    hay = ((copy or "") + " " + (cta_label or "")).lower()
    return next((h for h in CTA_HINTS if h in hay), None)


def analyze_copy(ad_row) -> dict:
    copy = ad_row.get("ad_copy") or ""
    return {
        "ad_id": ad_row.get("ad_id"),
        "sentences": sentences(copy),
        "cta_label": ad_row.get("cta"),
        "cta_hint": cta_hint(copy, ad_row.get("cta")),
        "incentives": incentive_phrases(copy),
        "word_count": len(copy.split()),
    }
