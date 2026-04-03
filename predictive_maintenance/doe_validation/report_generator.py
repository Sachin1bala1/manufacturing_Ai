"""DOE validation report generator."""

from __future__ import annotations

from typing import Dict, Any


class ReportGenerator:
    """Builds structured DOE validation report."""

    def build(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "objective": payload.get("objective"),
            "design_summary": payload.get("design_summary"),
            "data_summary": payload.get("data_summary"),
            "statistical_analysis": payload.get("statistical_analysis"),
            "anova": payload.get("anova"),
            "effects": payload.get("effects"),
            "diagnostics": payload.get("diagnostics"),
            "optimization": payload.get("optimization"),
            "confidence": payload.get("confidence"),
            "conclusion": payload.get("conclusion"),
            "deployment_verdict": payload.get("deployment_verdict"),
        }
