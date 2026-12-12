"""Model-assisted layer: real calls only when configured, cached by content hash.

Providers:
- ollama: local http://localhost:11434 (MERIDIAN_LLM_PROVIDER=ollama,
  MERIDIAN_LLM_MODEL=qwen2.5:3b, MERIDIAN_VISION_MODEL=qwen2.5vl:3b).
  Token counts come from prompt_eval_count/eval_count; local cost is $0.
- openai-compatible: chat/completions with bearer key from env.

Cache hits do not count as calls. Failures are recorded and callers fall back
to deterministic behavior. Nothing is fabricated.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import urllib.request
from pathlib import Path

from code.config import ModelConfig


def _cache_key(model: str, prompt: str, images: list[str]) -> str:
    h = hashlib.sha256()
    h.update(model.encode())
    h.update(prompt.encode())
    for im in images:
        h.update(im.encode()[:4096])
        h.update(str(len(im)).encode())
    return h.hexdigest()


def downscale_b64(image_bytes: bytes, max_side: int = 768) -> str:
    """Shrink images before sending to a local VL model (speed + context)."""
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=72)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return base64.b64encode(image_bytes).decode()


class ModelClient:
    def __init__(self, cfg: ModelConfig, cache_path: Path | None = None):
        self.cfg = cfg
        self.calls = 0
        self.cache_hits = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_usd = 0.0
        self.errors: list[str] = []
        self.cache_path = Path(cache_path) if cache_path else None
        self.cache: dict = {}
        if self.cache_path and self.cache_path.exists():
            try:
                self.cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except Exception:
                self.cache = {}

    @property
    def enabled(self) -> bool:
        return self.cfg.has_credentials

    def _save_cache(self) -> None:
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self.cache), encoding="utf-8")

    def generate_json(self, prompt: str, images_b64: list[str] | None = None,
                      vision: bool = False, num_predict: int = 220):
        """One JSON-mode generation. Returns dict or None (fallback signal)."""
        if not self.enabled:
            return None
        model = self.cfg.vision_model if vision else self.cfg.model
        if vision and not model:
            return None
        images = images_b64 or []
        key = _cache_key(model, prompt, images)
        if key in self.cache:
            self.cache_hits += 1
            return self.cache[key]
        try:
            if self.cfg.provider == "ollama":
                out = self._ollama(model, prompt, images, num_predict)
            else:
                out = self._openai(model, prompt, images, num_predict)
        except Exception as exc:
            self.errors.append(str(exc)[:200])
            return None
        if out is None:
            return None
        self.cache[key] = out
        self._save_cache()
        return out

    def _ollama(self, model, prompt, images, num_predict):
        body = {"model": model, "prompt": prompt, "stream": False, "format": "json",
                "options": {"temperature": self.cfg.temperature, "num_predict": num_predict}}
        if images:
            body["images"] = images
        req = urllib.request.Request(
            self.cfg.base_url.rstrip("/") + "/api/generate",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=self.cfg.timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.calls += 1
        self.input_tokens += int(data.get("prompt_eval_count") or 0)
        self.output_tokens += int(data.get("eval_count") or 0)
        text = data.get("response") or ""
        return json.loads(text) if text.strip() else None

    def _openai(self, model, prompt, images, num_predict):
        content: list = [{"type": "text", "text": prompt}]
        for im in images:
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + im}})
        body = {"model": model, "temperature": self.cfg.temperature, "max_tokens": num_predict,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": content}]}
        req = urllib.request.Request(
            self.cfg.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + os.environ[self.cfg.api_key_env]},
            method="POST")
        with urllib.request.urlopen(req, timeout=self.cfg.timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.calls += 1
        usage = data.get("usage") or {}
        self.input_tokens += int(usage.get("prompt_tokens") or 0)
        self.output_tokens += int(usage.get("completion_tokens") or 0)
        if isinstance(usage.get("cost"), (int, float)):
            self.cost_usd += float(usage["cost"])
        return json.loads(data["choices"][0]["message"]["content"])

    def complete_json(self, system: str, payload: dict):
        # Back-compat used by the orchestrator audit annotation.
        return self.generate_json(system + "\n\nData:\n" + json.dumps(payload)[:40000], num_predict=160)

    def usage(self) -> dict:
        return {
            "provider": self.cfg.provider or None,
            "model": self.cfg.model or None,
            "vision_model": self.cfg.vision_model or None,
            "calls": self.calls,
            "cache_hits": self.cache_hits,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "errors": self.errors[:5],
        }
