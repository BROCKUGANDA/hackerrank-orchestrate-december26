"""MERIDIAN entry point.

Usage (from repository root):
  python3 code/main.py                      # 500 scored requests -> output.csv
  python3 code/main.py --sample             # 37 sample requests -> output.sample.csv
  python3 code/main.py --limit 5 --resume   # partial / resumed run

Output row order follows the requests file. Writes are atomic; per-case
failures are isolated and reported, never silently dropped.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from code.agent.model_client import ModelClient  # noqa: E402
from code.config import RunConfig, load_model_config  # noqa: E402
from code.creative.asset_registry import AssetRegistry  # noqa: E402
from code.data.data_quality import run_checks  # noqa: E402
from code.data.database_registry import DatabaseRegistry  # noqa: E402
from code.data.repositories import Repositories  # noqa: E402
from code.orchestrator import Orchestrator  # noqa: E402

HEADER = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
          "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
JSON_COLS = ["allocations_json", "decision_metrics_json", "creative_recommendations_json",
             "comparisons_json", "evidence_refs_json"]


def _json_cell(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def write_output(path: Path, rows: list[dict]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(HEADER)
        for r in rows:
            w.writerow([
                r["case_id"],
                _json_cell(r["allocations_json"]),
                r["unallocated_budget_usd"],
                _json_cell(r["decision_metrics_json"]),
                _json_cell(r["creative_recommendations_json"]),
                _json_cell(r["comparisons_json"]),
                _json_cell(r["evidence_refs_json"]),
                r["rationale"],
            ])
    tmp.replace(path)


def fallback_row(request: dict, error: str) -> dict:
    return {
        "case_id": request["case_id"],
        "allocations_json": [],
        "unallocated_budget_usd": request.get("budget_usd") or 0,
        "decision_metrics_json": [],
        "creative_recommendations_json": [],
        "comparisons_json": [],
        "evidence_refs_json": [{"source_id": request["case_id"],
                                 "detail": f"Agent failure isolated for this case: {error[:160]}"}],
        "rationale": "Hold the spend: this case could not be planned automatically and is flagged in the trace for review.",
    }


def run(cfg: RunConfig) -> dict:
    reg = DatabaseRegistry(cfg.dataset_dir)
    requests = reg.load_requests(cfg.requests_csv)
    if cfg.limit:
        requests = requests[: cfg.limit]
    repo = Repositories(reg, cfg.dataset_dir)
    quality = run_checks(reg, requests)
    assets = AssetRegistry(repo, cfg.dataset_dir)
    cfg.traces_dir.mkdir(parents=True, exist_ok=True)
    client = ModelClient(cfg.model, cache_path=cfg.traces_dir / "model_cache.json")
    orch = Orchestrator(repo, assets, client)
    cfg.traces_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    failures: list[str] = []
    for req in requests:
        trace_path = cfg.traces_dir / f"{req['case_id']}.json"
        if cfg.resume and trace_path.exists():
            try:
                saved = json.loads(trace_path.read_text(encoding="utf-8"))
                if saved.get("output_row"):
                    rows.append(saved["output_row"])
                    continue
            except Exception:
                pass
        try:
            row, trace = orch.run_case(req)
        except Exception as exc:  # per-case isolation
            failures.append(f"{req['case_id']}: {exc}")
            row = fallback_row(req, str(exc))
            trace = {"case_id": req["case_id"], "error": str(exc)}
        trace["output_row"] = row
        trace["data_quality"] = quality
        trace["model_usage"] = client.usage()
        trace_path.write_text(json.dumps(trace, ensure_ascii=False, indent=1), encoding="utf-8")
        rows.append(row)
    write_output(cfg.output_csv, rows)
    summary = {"rows": len(rows), "failures": failures, "data_quality": quality,
               "model_usage": client.usage(), "output": str(cfg.output_csv)}
    (cfg.traces_dir / "_run_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MERIDIAN marketing intelligence agent")
    parser.add_argument("--requests", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--traces-dir", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--sample", action="store_true")
    args = parser.parse_args(argv)
    cfg = RunConfig()
    if args.sample:
        cfg.requests_csv = cfg.dataset_dir / "sample_marketing_requests.csv"
        cfg.output_csv = ROOT / "output.sample.csv"
        cfg.traces_dir = ROOT / "code" / "traces" / "sample"
    if args.requests:
        cfg.requests_csv = args.requests
    if args.output:
        cfg.output_csv = args.output
    if args.traces_dir:
        cfg.traces_dir = args.traces_dir
    if args.limit:
        cfg.limit = args.limit
    cfg.resume = args.resume
    summary = run(cfg)
    print(f"Wrote {summary['rows']} rows to {summary['output']}")
    if summary["failures"]:
        print(f"FAILURES ({len(summary['failures'])}):")
        for f in summary["failures"][:20]:
            print("  " + f)
        return 2
    print("No per-case failures.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
