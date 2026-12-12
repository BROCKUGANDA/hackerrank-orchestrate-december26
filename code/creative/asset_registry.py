"""Media asset registry: catalog paths resolved to local files with hashes."""
from __future__ import annotations

from pathlib import Path

from code.creative.creative_cache import file_hash
from code.data.repositories import Repositories


class AssetRegistry:
    def __init__(self, repo: Repositories, dataset_dir: Path):
        self.repo = repo
        self.dataset_dir = Path(dataset_dir)
        self._cache: dict[str, dict] = {}

    def resolve(self, ad_id: str) -> dict:
        if ad_id in self._cache:
            return self._cache[ad_id]
        ad = self.repo.ad(ad_id) or {}
        rel = ad.get("media_path") or ""
        path = self.dataset_dir / rel if rel else None
        info = {
            "ad_id": ad_id,
            "media_path": rel or None,
            "exists": bool(path and path.exists()),
            "ext": path.suffix.lower() if path else None,
            "sha256": file_hash(path) if (path and path.exists()) else None,
            "size_bytes": path.stat().st_size if (path and path.exists()) else None,
        }
        self._cache[ad_id] = info
        return info

    def inventory(self) -> list[dict]:
        return [self.resolve(a["ad_id"]) for a in self.repo.reg.ads]
