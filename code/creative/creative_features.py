"""Per-ad creative features combining copy, media and segment evidence."""
from __future__ import annotations

from pathlib import Path

from code.creative import copy_analyzer, video_inspector
from code.creative.asset_registry import AssetRegistry
from code.data.repositories import Repositories


def features_for_ad(asset_reg: AssetRegistry, repo: Repositories, ad_id: str,
                    delivery_ids, as_of: str) -> dict:
    ad = repo.ad(ad_id) or {}
    asset = asset_reg.resolve(ad_id)
    feats = {
        "ad": ad,
        "asset": asset,
        "copy": copy_analyzer.analyze_copy(ad) if ad else {},
        "segments": [],
        "duration_s": None,
    }
    if asset["ext"] == ".mp4" and asset["exists"]:
        feats["duration_s"] = video_inspector.probe_duration_s(
            Path(asset_reg.dataset_dir / asset["media_path"]))
    for did in delivery_ids:
        segs = repo.video_segments_asof(did, as_of)
        if segs:
            feats["segments"] = video_inspector.segment_rates(segs)
            feats["segments_delivery_id"] = did
            break
    return feats
