"""Base class for analytical components. Each returns structured findings."""
from __future__ import annotations

from code.models.decisions import Finding


class Component:
    name = "base"

    def run(self, ctx: dict) -> Finding:
        raise NotImplementedError
