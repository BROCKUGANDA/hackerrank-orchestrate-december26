# MERIDIAN Data Dictionary

Derived 2026-12-12 by direct introspection of `dataset/` (schema PRAGMAs, row counts,
distinct/null/duplicate probes) and cross-validated against the 37 worked sample plans in
`dataset/sample_output.csv`. Eight SQLite databases exist (not nine); one table each; no
declared FKs — all joins are by documented identifier convention and were verified
set-exact where noted.

## Files

| File | Table | Rows | Role |
|---|---|---|---|
| `ads.sqlite` | `ads` | 221 | Ad catalog: copy, CTA, media path, `ad_source` (`campaign` 207 / `peer` 14), brand, campaign_id |
| `case_scopes.sqlite` | `case_scopes` | 1,239 | Per-case scopes (market/audience/placement dimensions), `eligible`, `max_spend_usd` scope cap |
| `delivery_report.sqlite` | `delivery_report` | 2,155 | Deliveries: ad×scope runs with impressions/clicks/interactions/video_starts/spend |
| `outcome_reports.sqlite` | `outcome_reports` | 4,571 | Funnel + qualifying-outcome counts per delivery, by `reported_on` |
| `secondary_reports.sqlite` | `secondary_reports` | 2,193 | Protected-metric numerator/denominator per delivery, by `reported_on` |
| `ad_limits.sqlite` | `ad_limits` | 792 | Versioned per-(scope,ad) caps and signed terms (reasons carry contribution terms) |
| `ab_tests.sqlite` | `ab_tests` | 210 | Completed comparisons: arm → delivery assignments + design text |
| `video_segment_metrics.sqlite` | `video_segment_metrics` | 594 | Per-delivery video segment playback/CTA engagement (ms offsets in original video) |
| `marketing_requests.csv` | — | 500 scored | `case_id` unique (500), 30 campaigns, objectives: cost_per_outcome 418 / net_value 52 / max_confirmed_outcomes 30 |
| `sample_marketing_requests.csv` / `sample_output.csv` | — | 37 / 37 | Worked plans, zero case overlap with scored set |
| `campaign_briefs/*.md` | — | 30 | One brief per campaign; join on the `campaign_NN` ID line inside the file |
| `media/` | — | 88 files | 60 JPG + 28 MP4 under 39 brand dirs; 80 distinct paths referenced by `ads` |

## Relationships (verified)

- `delivery_report.ad_id → ads.ad_id`: exact set match (221 ads both sides).
- `delivery_report.scope_id → case_scopes.scope_id`: 1,236 of 1,239 scopes have deliveries.
- `outcome_reports.delivery_id → delivery_report.delivery_id`: exact set match (2,155).
- `secondary_reports` covers 2,096 deliveries; `video_segment_metrics` 270; `ab_tests` 210.
- `case_scopes.case_id → marketing_requests.case_id`; 45 peer scopes have NULL case_id/eligible.
- `ads.campaign_id → campaign_briefs` (by ID line). **Trap:** peer ads carry the *target*
  campaign_id under a foreign brand — client ads require `ad_source='campaign'`.
- `ad_limits.(scope_id, ad_id)` is a subset key (324 scopes × 94 ads), temporally versioned.

## Temporal semantics (cutoff = request `as_of`)

- Reports are **versioned snapshots**: UNIQUE(delivery, event/metric, reported_on).
  Correct value at cutoff = latest row with `reported_on ≤ as_of` per (delivery, event/metric).
  Never sum across versions; never use rows reported after `as_of`.
- **Provisional rows**: `count/numerator IS NULL ⇔ settles_on IS NOT NULL` (62 outcome, 77
  secondary). Latest-as-of row provisional ⇒ status `pending`, value null, expected = `settles_on`.
- `ad_limits`: apply latest row with `effective_on ≤ as_of` **and** `reported_on ≤ as_of`
  per (scope, ad). 174 (scope,ad) pairs have 3 versions; 68 rows are effective after reported.
  Signed contribution terms for reservation cases live in `ad_limits.reason` text.
- `ab_tests.reported_on ≤ as_of` required. `video_segment_metrics.reported_on ≤ as_of`.
- `delivery_date` is an event date only — there is no delivery publication date; each linked
  report's own `reported_on` governs knowability.

## Metrics

- Primary (per request `objective`/`success_event`): qualifying outcomes = latest outcome-report
  count for `event = success_event` per delivery, summed over the candidate's deliveries.
  `cost_per_outcome = spend / outcomes`; `max_confirmed_outcomes = outcomes`;
  `net_value = outcomes × unit_value − spend` (unit value from `outcome_value_usd`, per-ad signed
  terms in the question, or per-ad terms in `ad_limits.reason`; minus `incentive_cost_usd`
  per qualifying outcome where the request provides it).
- Secondary: `100 × numerator / denominator` from the latest secondary report matching the
  request's `secondary_metric`; operator/limit from the request (`≤` 490 rows, `≥` 10 audit rows);
  equality passes. Denominator is never 0 in-file; missing report ⇒ `unavailable`, provisional ⇒ `pending`.
- Same secondary metric name can appear at different `window_days` — window is part of identity
  within a delivery's history but the request names the metric; latest-as-of row is used.

## Nulls, duplicates, traps

- `video_starts` NULL on 1,252 deliveries (non-video) — absent, not zero.
- `case_scopes.max_spend_usd` NULL for all ineligible/peer scopes **and 80 eligible scopes**
  (eligible-but-uncapped ≠ ineligible).
- 59 deliveries have no secondary report; 3 scopes have no deliveries — absence is "no evidence".
- 10 duplicate (scope, ad, delivery_date) pairs — do not dedupe deliveries on that triple.
- 14 `ab_tests` comparisons have two `arm_02` deliveries — pool arms from underlying counts.
- `ads.ad_copy` NULL on 3 ads; `cta` NULL on 18.
- Brief totals are campaign-level context; per-case budget is `marketing_requests.budget_usd`.
