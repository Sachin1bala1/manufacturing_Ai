"""Optimization engine for DOE validation."""

from __future__ import annotations

from typing import Dict, Any

import pandas as pd


class OptimizationEngine:
    """Simple deterministic optimization from experimental grid."""

    def optimize(self, df: pd.DataFrame, factors: list[str], response: str) -> Dict[str, Any]:
        if response not in df.columns:
            return {
                "recommended_settings": {},
                "predicted_optimum": None,
                "risk_assessment": "Unknown",
                "sensitivity_ranking": [],
            }

        best_row = df.loc[df[response].idxmax()]
        settings = {f: best_row[f] for f in factors if f in df.columns}

        # Sensitivity ranking via absolute correlation (placeholder)
        ranking = []
        for f in factors:
            if f in df.columns and pd.api.types.is_numeric_dtype(df[f]):
                corr = df[f].corr(df[response])
                ranking.append({"factor": f, "sensitivity": abs(float(corr))})
        ranking = sorted(ranking, key=lambda x: x["sensitivity"], reverse=True)

        return {
            "recommended_settings": settings,
            "predicted_optimum": float(best_row[response]),
            "risk_assessment": "Medium",
            "sensitivity_ranking": ranking,
        }
