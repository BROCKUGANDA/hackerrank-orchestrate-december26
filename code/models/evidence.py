"""Evidence ledger types: every claim traces to a source record."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class LedgerEntry:
    source_type: str  # request|brief|scope|delivery|outcome|secondary|ad_limit|ad|ab_test|video_segment|media
    source_id: str
    case_id: str
    detail: str  # claim supported (serialized into evidence_refs detail)
    ad_id: str | None = None
    scope_id: str | None = None
    delivery_id: str | None = None
    reported_on: str | None = None
    settles_on: str | None = None
    limitation: str | None = None


@dataclass
class EvidenceBundle:
    case_id: str
    request: dict
    brief_text: str = ""
    campaign_id: str = ""
    objective: str = ""
    success_event: str = ""
    secondary_metric: str = ""
    secondary_operator: str = ""
    secondary_limit_pct: float | None = None
    as_of: str = ""
    decision_deadline: str = ""
    budget_usd: float = 0.0
    scopes: list[dict] = field(default_factory=list)  # all case scopes
    eligible_scopes: list[dict] = field(default_factory=list)
    deliveries: dict[str, list[dict]] = field(default_factory=dict)  # scope_id -> deliveries
    ledger: list[LedgerEntry] = field(default_factory=list)
    completeness: dict = field(default_factory=dict)

    def add(self, entry: LedgerEntry) -> None:
        self.ledger.append(entry)
