"""Planner agent: suggests deterministic analysis plan."""

from __future__ import annotations

from typing import Dict, Any


class PlannerAgent:
    """Inspects dataset schema and proposes analysis plan."""

    def plan(self, profile: Dict[str, Any]) -> Dict[str, Any]:
        # Deterministic plan skeleton (no AI-generated numbers)
        return {
            "steps": [
                {"id": "profile", "action": "summarize_dataset"},
                {"id": "doe", "action": "run_doe_validation_if_applicable"},
                {"id": "regression", "action": "fit_multivariate_regression"},
                {"id": "spc", "action": "generate_control_charts"},
                {"id": "pca", "action": "run_pca_if_numeric"},
            ],
            "notes": "Deterministic plan only. No AI-invented values.",
        }
