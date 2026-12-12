"""MERIDIAN runtime configuration.

Paths are resolved relative to the repository root (parent of code/) so the
documented command `python3 code/main.py` works from the checkout root.
Model-assisted layers are config-gated: they run only when an API key env var
is present. The deterministic pipeline never fabricates model calls.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = REPO_ROOT / "dataset"
CODE_DIR = REPO_ROOT / "code"


def _env_bool(name: str, default: bool = False) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() not in ("", "0", "false", "no", "off")


@dataclass(frozen=True)
class ModelConfig:
    """Optional LLM layer. Disabled unless explicitly configured."""

    enabled: bool = False
    provider: str = ""
    model: str = ""
    vision_model: str = ""
    api_key_env: str = ""
    base_url: str = ""
    temperature: float = 0.0
    timeout_s: float = 60.0
    max_concurrency: int = 1

    @property
    def has_credentials(self) -> bool:
        if not self.enabled:
            return False
        if self.provider == "ollama":
            return bool(self.base_url and self.model)
        return bool(self.api_key_env and os.environ.get(self.api_key_env))


def load_model_config() -> ModelConfig:
    return ModelConfig(
        enabled=_env_bool("MERIDIAN_LLM_ENABLED", False),
        provider=os.environ.get("MERIDIAN_LLM_PROVIDER", ""),
        model=os.environ.get("MERIDIAN_LLM_MODEL", ""),
        vision_model=os.environ.get("MERIDIAN_VISION_MODEL", ""),
        api_key_env=os.environ.get("MERIDIAN_LLM_API_KEY_ENV", ""),
        base_url=os.environ.get("MERIDIAN_LLM_BASE_URL", ""),
        temperature=float(os.environ.get("MERIDIAN_LLM_TEMPERATURE", "0.0") or 0.0),
        timeout_s=float(os.environ.get("MERIDIAN_LLM_TIMEOUT_S", "60") or 60),
        max_concurrency=max(1, int(os.environ.get("MERIDIAN_LLM_CONCURRENCY", "1") or 1)),
    )


@dataclass
class RunConfig:
    dataset_dir: Path = DATASET_DIR
    requests_csv: Path = DATASET_DIR / "marketing_requests.csv"
    output_csv: Path = REPO_ROOT / "output.csv"
    traces_dir: Path = CODE_DIR / "traces"
    limit: int | None = None
    resume: bool = False
    model: ModelConfig = field(default_factory=load_model_config)
    # Money is serialized as int when integral, else rounded to cents.
    money_decimals: int = 2
    metric_decimals: int = 2
