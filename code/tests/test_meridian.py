"""MERIDIAN unit/adversarial tests. Run: python3 -m pytest code/tests -q"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from code import questions as Q  # noqa: E402
from code.analytics import forecasting as F  # noqa: E402
from code.analytics import metrics as M  # noqa: E402
from code.analytics import optimizer as O  # noqa: E402
from code.data import temporal_filter as TF  # noqa: E402
from code.models.decisions import Candidate, MetricValue  # noqa: E402

LE = chr(60) + "="
GE = chr(62) + "="


def test_latest_report_respects_cutoff():
    rows = [
        {"report_id": "r2", "count": 5, "reported_on": "2026-01-10", "settles_on": None},
        {"report_id": "r3", "count": 9, "reported_on": "2026-01-20", "settles_on": None},
    ]
    assert TF.latest_report(rows, "2026-01-15", "count")["count"] == 5
    assert TF.latest_report(rows, "2026-01-09", "count") is None


def test_provisional_is_pending_not_zero():
    row = {"report_id": "r1", "count": None, "reported_on": "2026-01-10", "settles_on": "2026-01-17"}
    assert TF.report_status(row, "count") == "pending"
    assert TF.pending_expected_on(row) == "2026-01-17"


def test_safe_division_unavailable():
    assert M.rate_pct(1, 0) is None
    assert M.rate_pct(None, 10) is None
    assert M.rate_pct(1, 4) == 25.0


def test_meets_operator_equality_and_floors():
    assert M.meets_operator(10.0, LE, 10.0) is True
    assert M.meets_operator(10.01, LE, 10.0) is False
    assert M.meets_operator(92.0, GE, 92.0) is True
    assert M.meets_operator(91.9, GE, 92.0) is False


def test_signed_terms_effective_guard():
    q = ("The signed contribution terms published and effective on 2026-12-15 are "
         "$22 per qualifying unit for ad_09 and $25 for ad_11.")
    assert Q.signed_terms(q, "2026-12-16") == {"ad_09": 22.0, "ad_11": 25.0}
    assert Q.signed_terms(q, "2026-12-14") == {}


def test_shared_cap_latest_effective_wins():
    q = ("The shared cap covers ad_135 and ad_136 together. "
         "The shared cap published and effective on 2026-09-29 was $133. "
         "The shared cap published and effective on 2026-10-05 is $110.")
    ads, cap = Q.shared_cap(q, "2026-10-06")
    assert ads == {"ad_135", "ad_136"} and cap == 110.0
    ads, cap = Q.shared_cap(q, "2026-10-01")
    assert cap == 133.0


def test_test_prices_with_fee():
    p = Q.test_prices("requires at least $27 of media per arm plus a one-time $6 setup fee.")
    assert p["estimated_cost_usd"] == 60.0


def test_projection_floors():
    assert F.project_outcomes(100, 300, 10) == 3
    assert F.project_outcomes(100, 0, 10) is None
    assert F.project_outcomes(100, 300, None) is None


def _cand(ad, scope, value, spend=100.0, sec_value=5.0, cap=100.0):
    c = Candidate(ad_variant_id=ad, scope_id=scope, scope={"scope_id": scope, "region": "X"},
                  spend_usd=spend, qualifying_outcomes=10, eligible_scope=True)
    c.primary = MetricValue(name="cost_per_outcome", value=value, unit="USD", status="confirmed")
    c.secondary = MetricValue(name="s", value=sec_value, unit="percent", status="confirmed",
                              meets_limit=True)
    c.secondary_operator = LE
    c.scope_cap_usd = cap
    c.meets_limit = True
    c.fundable = True
    return c


def test_optimizer_respects_scope_cap_and_budget():
    a = _cand("ad_1", "scope_1", 2.0)
    b = _cand("ad_2", "scope_1", 3.0)
    out = O.allocate_standard([b, a], "cost_per_outcome", 150.0)
    total = sum(x["allocation_usd"] for x in out)
    assert total == 100.0  # scope cap binds across both ads
    assert out[0]["ad_variant_id"] == "ad_1"


def test_optimizer_zero_budget_allocates_nothing():
    a = _cand("ad_1", "scope_1", 2.0)
    assert O.allocate_standard([a], "cost_per_outcome", 0.0) == []


def test_optimizer_shared_cap():
    a = _cand("ad_135", "scope_1", 2.0, cap=500.0)
    b = _cand("ad_136", "scope_2", 3.0, cap=500.0)
    a.scope_cap_usd = b.scope_cap_usd = 500.0
    out = O.allocate_standard([a, b], "cost_per_outcome", 500.0,
                              shared_cap_usd=110.0, shared_ads={"ad_135", "ad_136"})
    assert sum(x["allocation_usd"] for x in out) == 110.0


def test_downscale_b64_shrinks_and_stays_jpeg():
    import base64
    import io

    from PIL import Image

    from code.agent.model_client import downscale_b64

    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), (200, 100, 50)).save(buf, format="JPEG")
    out = base64.b64decode(downscale_b64(buf.getvalue(), max_side=640))
    img = Image.open(io.BytesIO(out))
    assert max(img.size) == 640
    assert img.format == "JPEG"


def test_apparent_winner_violating_secondary_unfunded():
    # covered end-to-end by sample regression; unit-check the gate helpers here
    assert M.meets_operator(12.0, LE, 10.0) is False
    assert M.meets_operator(4.0, LE, 10.0) is True
