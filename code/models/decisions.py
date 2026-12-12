"""Internal candidate/decision structures shared by agents and optimizer."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class MetricValue:
    name: str
    value: float | int | None
    unit: str
    status: str  # confirmed|pending|unavailable|partial_window|projected
    # provenance
    report_ids: list[str] = field(default_factory=list)
    numerator: int | None = None
    denominator: int | None = None
    settles_on: str | None = None  # expected date when pending
    meets_limit: bool | None = None  # secondary only


@dataclass
class Candidate:
    """One ad_variant x scope pair with reconstructed historical evidence."""

    ad_variant_id: str
    scope_id: str
    scope: dict
    deliveries: list[dict] = field(default_factory=list)  # delivery rows
    spend_usd: float = 0.0
    qualifying_outcomes: int | None = None
    outcome_status: str = "unavailable"
    outcome_report_ids: list[str] = field(default_factory=list)
    outcome_settles_on: str | None = None
    impressions: int = 0
    clicks: int = 0
    primary: MetricValue | None = None
    secondary: MetricValue | None = None
    secondary_operator: str = ""
    secondary_limit: float | None = None
    meets_limit: bool | None = None
    scope_cap_usd: float | None = None  # None = uncapped
    ad_cap_usd: float | None = None  # None = no ad limit row
    ad_limit_id: str | None = None
    ad_limit_reason: str | None = None
    eligible_scope: bool = False
    is_peer_ad: bool = False
    fundable: bool = False
    rank_key: float | None = None  # objective-sorted key (set by performance analyst)
    unit_value_usd: float | None = None  # net_value unit contribution
    confidence: dict = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def cap_usd(self) -> float:
        caps = [c for c in (self.scope_cap_usd, self.ad_cap_usd) if c is not None]
        return min(caps) if caps else float("inf")


@dataclass
class Finding:
    component: str
    summary: str
    evidence_ids: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
