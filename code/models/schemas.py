"""Pydantic schemas for structured agent findings and output cells."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

MetricStatus = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]


class Metric(BaseModel):
    name: str
    value: float | int | None
    unit: str
    status: MetricStatus


class SecondaryMetric(Metric):
    operator: str | None = None
    limit: float | int | None = None
    meets_limit: bool | None = None
    numerator: int | None = None
    denominator: int | None = None


class ScopeRef(BaseModel):
    scope_id: str


class DecisionMetricEntry(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    spend_usd: float | None = None
    qualifying_outcomes: int | None = None
    primary: Metric
    secondary: SecondaryMetric


class Allocation(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    allocation_usd: float | int


class CreativeRecommendation(BaseModel):
    ad_variant_id: str | None
    element: str
    proposed_change: str
    reference: str | None = None
    reason: str | None = None
    source_id: str | None = None


class Comparison(BaseModel):
    status: Literal["analyzed", "proposed"]
    comparison_id: str | None
    arms: list[str]
    varied: list[str]
    held_fixed: list[str]
    finding: str | None = None
    decision_rule: str | None = None
    estimated_cost_usd: float | int | None = None
    available_for_test_usd: float | int | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None
    extras: dict[str, Any] = Field(default_factory=dict)


class EvidenceRef(BaseModel):
    source_id: str
    detail: str


class OutputRow(BaseModel):
    case_id: str
    allocations: list[Allocation]
    unallocated_budget_usd: float | int
    decision_metrics: list[DecisionMetricEntry]
    creative_recommendations: list[CreativeRecommendation]
    comparisons: list[Comparison]
    evidence_refs: list[EvidenceRef]
    rationale: str
