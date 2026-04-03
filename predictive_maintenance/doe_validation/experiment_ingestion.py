"""Experiment ingestion and validation for DOE validation engine."""

from __future__ import annotations

from typing import Dict, Any, List

import numpy as np
import pandas as pd


class ExperimentIngestionService:
    """Validates experiment results for DOE validation."""

    def ingest(self, df: pd.DataFrame, factors: List[str], response: str) -> Dict[str, Any]:
        df = df.copy()
        result: Dict[str, Any] = {"errors": [], "warnings": []}

        if response not in df.columns:
            result["errors"].append(f"Response column '{response}' not found.")
            return result

        missing = [f for f in factors if f not in df.columns]
        if missing:
            result["errors"].append(f"Missing factor columns: {', '.join(missing)}")
            return result

        # Basic cleaning
        df = df.replace([np.inf, -np.inf], np.nan)
        missing_counts = df.isna().sum().to_dict()
        if any(v > 0 for v in missing_counts.values()):
            result["warnings"].append("Missing values detected. Rows with NaN should be handled before analysis.")

        # Factor balance check (counts per level)
        factor_balance = {}
        for f in factors:
            factor_balance[f] = df[f].value_counts(dropna=False).to_dict()
        result["factor_balance"] = factor_balance

        # Replicate consistency (variance across replicates per factor combo)
        try:
            group_cols = factors
            grouped = df.groupby(group_cols)[response].agg(["mean", "std", "count"]).reset_index()
            result["replicate_summary"] = grouped.to_dict(orient="records")
        except Exception:
            result["warnings"].append("Replicate consistency check failed.")

        # Response distribution checks
        result["response_summary"] = {
            "mean": float(df[response].mean()),
            "std": float(df[response].std()),
            "min": float(df[response].min()),
            "max": float(df[response].max()),
        }

        result["rows"] = int(df.shape[0])
        result["clean_df"] = df
        return result
