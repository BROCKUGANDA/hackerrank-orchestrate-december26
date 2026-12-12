"""Funnel reconstruction: exposure to qualifying outcome per delivery.

Stage counts come from the latest-as-of outcome report per event (temporal
filter applied by the repository layer). Missing stages stay absent (None),
never zero-filled.
"""
from __future__ import annotations


def safe_rate(numerator, denominator):
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def funnel_for_delivery(reports_by_event: dict, delivery_row: dict) -> dict:
    counts = {}
    for event, row in reports_by_event.items():
        if row is not None and row.get("count") is not None:
            counts[event] = row["count"]
    return {
        "delivery_id": delivery_row["delivery_id"],
        "impressions": delivery_row.get("impressions"),
        "clicks": delivery_row.get("clicks"),
        "interactions": delivery_row.get("interactions"),
        "video_starts": delivery_row.get("video_starts"),
        "spend_usd": delivery_row.get("spend_usd"),
        "stage_counts": counts,
        "ctr": safe_rate(delivery_row.get("clicks"), delivery_row.get("impressions")),
        "cpc": safe_rate(delivery_row.get("spend_usd"), delivery_row.get("clicks")),
        "cpm": (
            1000.0 * delivery_row["spend_usd"] / delivery_row["impressions"]
            if delivery_row.get("impressions") and delivery_row.get("spend_usd") is not None
            else None
        ),
    }
