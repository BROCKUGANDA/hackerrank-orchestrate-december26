"""Central temporal filtering.

One rule set, applied everywhere, so no agent can accidentally use evidence
published after a request's `as_of` cutoff:

- Outcome/secondary reports are versioned snapshots keyed by (delivery, event/metric,
  reported_on). The value knowable at cutoff is the latest row with reported_on <= as_of.
  A latest row with a NULL count/numerator is provisional: it settles on `settles_on`
  (expected date) and is reported as `pending`, never as zero.
- Ad limits are versioned by (scope, ad): the applicable row is the latest with
  effective_on <= as_of AND reported_on <= as_of (ordered by effective_on, then reported_on).
- Signed question terms (contribution/shared cap) apply only when their
  published/effective date <= as_of.
"""
from __future__ import annotations


def latest_report(rows: list[dict], as_of: str, value_key: str) -> dict | None:
    """Latest snapshot knowable at cutoff, or None if nothing published yet."""
    eligible = [r for r in rows if r.get("reported_on") and r["reported_on"] <= as_of]
    if not eligible:
        return None
    return max(eligible, key=lambda r: (r["reported_on"], r["report_id"]))


def report_status(row: dict | None, value_key: str) -> str:
    """confirmed | pending | unavailable for a latest-as-of report row."""
    if row is None:
        return "unavailable"
    if row.get(value_key) is None:
        return "pending"
    return "confirmed"


def applicable_ad_limit(rows: list[dict], as_of: str) -> dict | None:
    """Latest effective+reported ad-limit row knowable at cutoff."""
    eligible = [
        r
        for r in rows
        if r.get("effective_on") and r["effective_on"] <= as_of
        and r.get("reported_on") and r["reported_on"] <= as_of
    ]
    if not eligible:
        return None
    return max(eligible, key=lambda r: (r["effective_on"], r["reported_on"], r["limit_id"]))


def term_is_effective(effective_on: str | None, as_of: str) -> bool:
    return effective_on is None or effective_on <= as_of


def pending_expected_on(row: dict | None) -> str | None:
    if row is None:
        return None
    return row.get("settles_on")
