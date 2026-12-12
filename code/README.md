# MERIDIAN — solution README

Evidence-driven marketing intelligence, budget allocation and experimentation
agent for HackerRank Orchestrate December 2026 ("Are the Campaigns Working?").

## Reproduce output.csv (500 scored requests)

From the repository root (Python 3.11+, dependencies in `requirements.txt`):

```bash
pip install -r code/requirements.txt
python3 code/main.py            # writes output.csv at repo root, traces to code/traces/
```

Sample validation (37 worked plans):

```bash
python3 code/main.py --sample   # writes output.sample.csv; allocations match sample_output.csv 37/37
```

Evaluator (independent recomputation; writes evaluation reports):

```bash
python3 code/evaluation/main.py # writes code/evaluation/evaluation.md + usage_report.md
```

Tests:

```bash
python3 -m pytest code/tests -q # 12 passed
```

## How it works

- **Data layer** (`data/`): loads all 8 SQLite stores + briefs + requests once.
  Temporal filtering is centralized (`temporal_filter.py`): the value knowable
  at a request's `as_of` is the latest report with `reported_on ≤ as_of`;
  a NULL count/numerator latest row is `pending` (expected `settles_on`),
  never zero. Ad limits resolve latest `effective_on ≤ as_of` and
  `reported_on ≤ as_of` row per (scope, ad).
- **Candidates**: every eligible (ad_variant × scope) pair from deliveries in
  the case's eligible scopes, with pooled spend/outcomes and secondary
  numerator/denominator from underlying counts.
- **Metrics**: primary by objective — cost per qualifying outcome,
  confirmed outcome count, or net value (unit value from the request column,
  per-ad signed terms in question prose, or signed terms in ad-limit reason
  text for reservation cases; minus per-order incentive where provided).
  Secondary uses the request's operator/limit; equality passes.
- **Allocation**: constrained greedy in objective rank order (net value ranks
  per dollar of observed spend, per case_12 wording), each fundable candidate
  up to min(remaining budget, remaining scope cap, ad cap). Fundable requires
  settled primary + settled secondary-meets-limit. Template modes parsed from
  request prose: signed-block single complete block, reservation (projected
  net, at most one, abstain if non-positive), fixed booking options, shared
  cap across ads, net-value single block, test-slot (rollout first, test cost
  assessed against the remainder, kept out of `unallocated_budget_usd`).
  Abstention is a first-class outcome: 47/500 cases allocate nothing.
- **Creative** (`creative/`): copy sentence analysis, media registry with
  content hashes, image dimensions via Pillow, video duration via ffprobe
  when present, and video-segment engagement (CTA clicks per 100 playbacks
  by original-video timestamp). Recommendations fire only when the request
  asks for an edit/test/new creative; references cite exact copy lines or
  segment bounds. No visual claims are made without a configured vision model.
- **Comparisons**: completed tests pooled from underlying counts per arm
  (spend, outcomes, cost per outcome, secondary rate/pass), with attribution
  caveats unless the design isolates one element. Proposed tests state arms,
  varied, held_fixed and a decision rule; test-slot cases add
  `estimated_cost_usd` (both arms + one-time fee), `available_for_test_usd`,
  `fits_budget`, and `fits_deadline` only when a result date is stated.
- **Model layer**: optional and config-gated, used in the final run against a
  local Ollama server. It (a) drafts concrete replacement sentences for
  copy-test creative recommendations and (b) inspects the later-segment frame
  of video-opening recommendations with a vision model (ffmpeg-extracted
  frame at the cited original-video timestamp), enriching the proposed change
  with the observed subject. All calls are cached by content hash
  (`traces/model_cache.json`), validated (length, banned parroting, JSON
  schema), and fall back deterministically on failure — eligibility, caps and
  budget checks always win over model output. Enable with:

  ```bash
  # local models: ollama pull qwen2.5:3b qwen2.5vl:3b
  MERIDIAN_LLM_ENABLED=1 MERIDIAN_LLM_PROVIDER=ollama \
  MERIDIAN_LLM_MODEL=qwen2.5:3b MERIDIAN_VISION_MODEL=qwen2.5vl:3b \
  MERIDIAN_LLM_BASE_URL=http://localhost:11434 python3 code/main.py
  ```

  Without these vars the pipeline runs fully deterministically (fast, no
  calls). Token counts and costs for the producing run are in
  `evaluation/usage_report.md` (local inference: $0; counters from the
  producing run's `traces/_run_summary.json`).
- **Audit + evaluator** (`agent/decision_auditor.py`, `evaluation/`):
  allocations are re-checked against eligibility, caps and reconciliation;
  the evaluator independently recomputes metrics from source DBs and gives
  one verdict per scored case in `evaluation/evaluation.md` (500 PASS).

## Determinism / costs

Deterministic core: allocations/metrics are pure functions of the inputs
(temperature 0 everywhere). The default run makes no network calls and
regenerates byte-identical `output.csv` in seconds. The optional
model-assisted run adds local Ollama calls for creative drafting/vision
(cached by content hash; $0 local cost) and takes minutes. Runtime
dependencies: pandas/numpy/scipy/pydantic/Pillow (see `requirements.txt`);
the hot path uses stdlib sqlite3/csv plus plain arithmetic.
