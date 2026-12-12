"""Local image inspection (dimensions/mode). No visual claims are made from
pixels alone; semantic inspection requires a configured vision model."""
from __future__ import annotations

from pathlib import Path


def inspect_image(path: Path) -> dict:
    result = {"path": str(path), "exists": path.exists(), "width": None, "height": None, "mode": None}
    if not path.exists():
        return result
    try:
        from PIL import Image

        with Image.open(path) as img:
            result["width"], result["height"] = img.size
            result["mode"] = img.mode
            result["format"] = img.format
    except Exception as exc:  # recorded, not hidden
        result["error"] = str(exc)
    return result
