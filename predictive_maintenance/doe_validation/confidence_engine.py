"""Confidence scoring for DOE validation."""

from __future__ import annotations

from typing import Dict, Any

import numpy as np


class ConfidenceEngine:
    """Compute weighted confidence score for production readiness."""

    def score(self, stats: Dict[str, Any], data_quality: Dict[str, Any]) -> Dict[str, Any]:
        model = stats.get("model_summary", {})
        r2 = model.get("adj_r2") or 0.0
        rmse = model.get("rmse") or 0.0
        n = data_quality.get("rows") or 0

        # Placeholder deterministic scoring
        sample_power = min(1.0, n / 30) if n else 0.0
        model_fit = max(0.0, min(1.0, r2))
        variance_score = 1.0 / (1.0 + rmse) if rmse is not None else 0.0
        data_quality_score = 1.0 if not data_quality.get("errors") else 0.3

        confidence = (
            0.25 * sample_power
            + 0.30 * model_fit
            + 0.20 * variance_score
            + 0.15 * data_quality_score
            + 0.10 * (1.0 if (data_quality.get("warnings") == []) else 0.6)
        )

        score = int(round(confidence * 100))
        if score >= 80:
            level = "VALIDATED"
        elif score >= 60:
            level = "HIGH"
        elif score >= 40:
            level = "MEDIUM"
        else:
            level = "LOW"

        return {
            "confidence_score": score,
            "confidence_level": level,
            "uncertainty_interval": None,
            "statistical_power": float(sample_power),
            "model_trust_index": float(model_fit),
        }
