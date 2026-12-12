"""In-memory registry over the supplied SQLite/CSV/markdown inputs.

All tables are loaded once (the full corpus is ~2.3 MB of SQLite) and indexed by
their natural keys. Every later stage reads through `repositories.py`, which
applies temporal filtering centrally.
"""
from __future__ import annotations

import csv
import sqlite3
from collections import defaultdict
from pathlib import Path


def _rows(db_path: Path, table: str) -> list[dict]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(f'SELECT * FROM "{table}"').fetchall()]
    finally:
        con.close()


class DatabaseRegistry:
    def __init__(self, dataset_dir: Path):
        self.dataset_dir = Path(dataset_dir)
        d = self.dataset_dir
        self.ads = _rows(d / "ads.sqlite", "ads")
        self.case_scopes = _rows(d / "case_scopes.sqlite", "case_scopes")
        self.deliveries = _rows(d / "delivery_report.sqlite", "delivery_report")
        self.outcome_reports = _rows(d / "outcome_reports.sqlite", "outcome_reports")
        self.secondary_reports = _rows(d / "secondary_reports.sqlite", "secondary_reports")
        self.ad_limits = _rows(d / "ad_limits.sqlite", "ad_limits")
        self.ab_tests = _rows(d / "ab_tests.sqlite", "ab_tests")
        self.video_segments = _rows(d / "video_segment_metrics.sqlite", "video_segment_metrics")
        self._index()

    def _index(self) -> None:
        self.ads_by_id = {r["ad_id"]: r for r in self.ads}
        self.scopes_by_case: dict[str, list[dict]] = defaultdict(list)
        self.scopes_by_id: dict[str, dict] = {}
        for s in self.case_scopes:
            self.scopes_by_id[s["scope_id"]] = s
            if s.get("case_id"):
                self.scopes_by_case[s["case_id"]].append(s)
        self.deliveries_by_id = {r["delivery_id"]: r for r in self.deliveries}
        self.deliveries_by_scope: dict[str, list[dict]] = defaultdict(list)
        for r in self.deliveries:
            self.deliveries_by_scope[r["scope_id"]].append(r)
        self.outcomes_by_delivery: dict[str, dict[str, list[dict]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for r in self.outcome_reports:
            self.outcomes_by_delivery[r["delivery_id"]][r["event"]].append(r)
        self.secondary_by_delivery: dict[str, dict[str, list[dict]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for r in self.secondary_reports:
            self.secondary_by_delivery[r["delivery_id"]][r["metric"]].append(r)
        self.limits_by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for r in self.ad_limits:
            self.limits_by_pair[(r["scope_id"], r["ad_id"])].append(r)
        self.ab_by_delivery: dict[str, list[dict]] = defaultdict(list)
        self.ab_by_comparison: dict[str, list[dict]] = defaultdict(list)
        for r in self.ab_tests:
            self.ab_by_delivery[r["delivery_id"]].append(r)
            self.ab_by_comparison[r["comparison_id"]].append(r)
        self.video_by_delivery: dict[str, list[dict]] = defaultdict(list)
        for r in self.video_segments:
            self.video_by_delivery[r["delivery_id"]].append(r)
        # Campaign briefs: join on the campaign_NN id line inside each file.
        self.briefs: dict[str, str] = {}
        briefs_dir = self.dataset_dir / "campaign_briefs"
        if briefs_dir.is_dir():
            for p in sorted(briefs_dir.glob("*.md")):
                text = p.read_text(encoding="utf-8", errors="replace")
                cid = _campaign_id_of(text)
                if cid:
                    self.briefs[cid] = text

    def load_requests(self, csv_path: Path) -> list[dict]:
        with open(csv_path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            for k in ("budget_usd", "outcome_value_usd", "incentive_cost_usd", "secondary_limit_pct"):
                v = r.get(k)
                r[k] = float(v) if v not in (None, "") else None
        return rows


def _campaign_id_of(text: str) -> str | None:
    import re

    m = re.search(r"(campaign_\d+)", text)
    return m.group(1) if m else None
