"""Video inspection: duration via ffprobe when present; segment engagement
from video_segment_metrics (original-video millisecond offsets)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def probe_duration_s(path: Path):
    if not path.exists() or not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=30,
        )
        return float(out.stdout.strip())
    except Exception:
        return None


def extract_frame(path, at_ms: int, out_path) -> bool:
    """Extract one frame at an original-video millisecond offset via ffmpeg."""
    if not shutil.which("ffmpeg") or not Path(path).exists():
        return False
    try:
        sec = max(0.0, at_ms / 1000.0)
        r = subprocess.run(
            ["ffmpeg", "-y", "-ss", f"{sec:.3f}", "-i", str(path),
             "-frames:v", "1", "-q:v", "4", str(out_path)],
            capture_output=True, timeout=60,
        )
        return r.returncode == 0 and Path(out_path).exists()
    except Exception:
        return False


def fmt_ts(ms: int) -> str:
    """Millisecond offset to mm:ss.s (sample convention)."""
    total_s = ms / 1000.0
    mm = int(total_s // 60)
    ss = total_s - 60 * mm
    sec = f"{ss:04.1f}" if ss >= 10 or mm else f"{ss:04.1f}"
    return f"{mm:02d}:{sec}"


def segment_rates(segments) -> list[dict]:
    out = []
    for s in segments:
        starts = s.get("playbacks_at_start") or 0
        clicks = s.get("cta_clicks") or 0
        out.append({
            "segment_report_id": s["segment_report_id"],
            "start_ms": s["segment_start_ms"],
            "end_ms": s["segment_end_ms"],
            "reference": fmt_ts(s["segment_start_ms"]) + chr(8211) + fmt_ts(s["segment_end_ms"]),
            "playbacks_at_start": starts,
            "cta_clicks": clicks,
            "cta_per_100": (100.0 * clicks / starts) if starts else None,
        })
    return out
