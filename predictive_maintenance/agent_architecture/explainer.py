"""Explainer agent: produces narrative from validated results only."""

from __future__ import annotations

from typing import Dict, Any


class ExplainerAgent:
    """Generates human-readable summary from deterministic results."""

    def explain(self, validated: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "summary": "Explanation generated from validated deterministic outputs only.",
            "details": validated,
        }
