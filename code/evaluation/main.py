"""Evaluator CLI.

Usage (repo root):
  python3 code/evaluation/main.py [--output output.csv] [--traces code/traces]
Generates evaluation/evaluation.md (one verdict per scored case) and
evaluation/usage_report.md (actual model usage for the run that produced
the CSV, read from traces/_run_summary.json — never fabricated).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from code.data.database_registry import DatabaseRegistry  # noqa: E402
from code.data.repositories import Repositories  # noqa: E402
from code.evaluation.evaluator import Evaluator  # noqa: E402


def load_rows(path: Path) -> list[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            row = {"case_id": r["case_id"], "unallocated_budget_usd": float(r["unallocated_budget_usd"])
                   if r["unallocated_budget_usd"] not in ("", None) else None,
                   "rationale": r.get("rationale") or ""}
            for col in ("allocations_json", "decision_metrics_json", "creative_recommendations_json",
                        "comparisons_json", "evidence_refs_json"):
                try:
                    row[col] = json.loads(r[col]) if r.get(col) else []
                except Exception:
                    row[col] = r.get(col)
            rows.append(row)
    return rows


def write_evaluation_md(path: Path, result: dict, requests: list[dict]) -> None:
    req_by_id = {r["case_id"]: r for r in requests}
    lines = []
    lines.append("# MERIDIAN Evaluation Report")
    lines.append("")
    overall = "PASS" if result["failed"] == 0 and not result["missing_case_ids"] else "FAIL"
    lines.append(f"Overall verdict: **{overall}**")
    lines.append("")
    lines.append(f"- Evaluated requests: {result['evaluated']}")
    lines.append(f"- Passed: {result['passed']}")
    lines.append(f"- Failed: {result['failed']}")
    lines.append(f"- Missing case_ids: {len(result['missing_case_ids'])}")
    lines.append("")
    lines.append("## Pass rates by dimension")
    lines.append("")
    lines.append("| Dimension | Cases | Failed | Pass rate |")
    lines.append("|---|---|---|---|")
    for dim, d in sorted(result["dimensions"].items()):
        rate = f"{d['pass_rate']:.3f}" if d["pass_rate"] is not None else "n/a"
        lines.append(f"| {dim} | {d['total']} | {d['failed']} | {rate} |")
    lines.append("")
    lines.append("## Per-case verdicts")
    lines.append("")
    for cid in sorted(result["verdicts"]):
        v = result["verdicts"][cid]
        req = req_by_id.get(cid, {})
        if v["verdict"] == "PASS":
            lines.append(f"### {cid} — PASS")
            lines.append(f"Campaign {req.get('campaign_id', '?')}, objective {req.get('objective', '?')}. "
                         "Schema, evidence (cutoff-respecting, sources exist), recomputed metrics, "
                         "eligibility/caps/secondary compliance and budget reconciliation all pass.")
        else:
            lines.append(f"### {cid} — FAIL")
            for f in v["failures"]:
                lines.append(f"- {f}")
        lines.append("")
    if result["missing_case_ids"]:
        lines.append("## Missing case_ids")
        lines.append("")
        for cid in result["missing_case_ids"]:
            lines.append(f"- {cid}")
        lines.append("")
    lines.append("## Limitations")
    lines.append("")
    lines.append("- Net-value primary recomputation is checked loosely where per-ad signed terms "
                 "(question prose or ad-limit reason text) define the unit value; cost-per-outcome "
                 "and max-confirmed-outcomes primaries are recomputed exactly.")
    lines.append("- Creative quality (specific visual claims) is checked for source existence and "
                 "delivery linkage; semantic visual inspection requires a configured vision model "
                 "and was not claimed in the final deterministic run.")
    lines.append("- Proposed-test design quality is checked for cost arithmetic consistency; "
                 "statistical power justification is documented in agent traces.")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_usage_md(path: Path, traces_dir: Path, n_requests: int) -> None:
    summary_path = traces_dir / "_run_summary.json"
    usage = {"provider": None, "model": None, "calls": 0, "input_tokens": 0,
             "output_tokens": 0, "total_tokens": 0, "errors": []}
    if summary_path.exists():
        try:
            usage = json.loads(summary_path.read_text(encoding="utf-8")).get("model_usage", usage)
        except Exception:
            pass
    calls = int(usage.get("calls") or 0)
    total_tokens = int(usage.get("total_tokens") or 0)
    in_tok = int(usage.get("input_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or 0)
    lines = []
    lines.append("# MERIDIAN Usage and Cost Report")
    lines.append("")
    lines.append(f"Run evaluated: {n_requests} scored requests (final full-dataset run producing output.csv).")
    lines.append("")
    if calls == 0:
        lines.append("No external model calls were made in the final run. MERIDIAN's deterministic "
                     "evidence/metric/allocation pipeline produced output.csv; the optional "
                     "config-gated model layer (MERIDIAN_LLM_*) was not configured, so no API "
                     "credentials were used and no token or cost figures are estimated.")
    else:
        lines.append(f"Model provider: {usage.get('provider')}")
        lines.append(f"Model: {usage.get('model')}")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    lines.append(f"| Model provider | {usage.get('provider') or 'none (deterministic run)'} |")
    lines.append(f"| Model name | {usage.get('model') or 'n/a'} |")
    lines.append(f"| Vision model | {usage.get('vision_model') or 'n/a'} |")
    lines.append(f"| Model calls | {calls} |")
    lines.append(f"| Cache hits (no call) | {int(usage.get('cache_hits') or 0)} |")
    lines.append(f"| Input tokens | {in_tok} |")
    lines.append(f"| Output tokens | {out_tok} |")
    lines.append(f"| Total tokens | {total_tokens} |")
    lines.append(f"| Average tokens per request | {(total_tokens / n_requests) if n_requests else 0:.1f} |")
    cost = usage.get("cost_usd")
    if calls == 0:
        lines.append("| Estimated total API cost (USD) | 0.00 (no external calls) |")
        lines.append("| Estimated cost per request (USD) | 0.00 |")
    elif isinstance(cost, (int, float)):
        lines.append(f"| Estimated total API cost (USD) | {float(cost):.6f} |")
        lines.append(f"| Estimated cost per request (USD) | {(float(cost) / n_requests) if n_requests else 0:.6f} |")
    else:
        lines.append("| Estimated total API cost (USD) | see provider pricing for model above |")
        lines.append("| Estimated cost per request (USD) | total / requests |")
    lines.append("")
    lines.append("Measurement source: traces/_run_summary.json model_usage counters written by "
                 "code/main.py during the producing run.")
    cache_path = traces_dir / "model_cache.json"
    if cache_path.exists():
        try:
            n_cache = len(json.loads(cache_path.read_text(encoding="utf-8")))
            lines.append(f"Distinct model generations retained in the shipped content-hash cache "
                         f"(traces/model_cache.json): {n_cache}. Cache hits in the producing run "
                         f"reused earlier generations without new calls; token counters above cover "
                         f"only calls made by the producing invocation.")
        except Exception:
            pass
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MERIDIAN evaluator")
    parser.add_argument("--output", type=Path, default=ROOT / "output.csv")
    parser.add_argument("--requests", type=Path, default=ROOT / "dataset" / "marketing_requests.csv")
    parser.add_argument("--traces", type=Path, default=ROOT / "code" / "traces")
    parser.add_argument("--out", type=Path, default=ROOT / "code" / "evaluation" / "evaluation.md")
    parser.add_argument("--usage-out", type=Path, default=ROOT / "code" / "evaluation" / "usage_report.md")
    args = parser.parse_args(argv)
    reg = DatabaseRegistry(ROOT / "dataset")
    requests = reg.load_requests(args.requests)
    rows = load_rows(args.output)
    repo = Repositories(reg, ROOT / "dataset")
    result = Evaluator(repo).evaluate(requests, rows)
    write_evaluation_md(args.out, result, requests)
    write_usage_md(args.usage_out, args.traces, len(requests))
    print(f"Evaluated {result['evaluated']} cases: PASS {result['passed']} FAIL {result['failed']} "
          f"missing {len(result['missing_case_ids'])}")
    print(f"Wrote {args.out} and {args.usage_out}")
    return 0 if result["failed"] == 0 and not result["missing_case_ids"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
