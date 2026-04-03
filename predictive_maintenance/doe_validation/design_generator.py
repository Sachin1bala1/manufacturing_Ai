"""DOE design generator (validation-grade)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Dict, Any

import numpy as np
import pandas as pd

try:
    from pyDOE2 import ff2n, fracfact, pbdesign, ccdesign, bbdesign, oa_design
except Exception:  # pragma: no cover
    ff2n = None
    fracfact = None
    pbdesign = None
    ccdesign = None
    bbdesign = None
    oa_design = None


@dataclass
class FactorSpec:
    name: str
    low: float | None = None
    high: float | None = None
    levels: List[str] | None = None


class DesignGenerator:
    """Deterministic DOE design generation."""

    def generate(self, method: str, factors: List[FactorSpec], center_points: int = 0, replicates: int = 1) -> Dict[str, Any]:
        method = method.lower().replace(" ", "_")
        replicates = max(1, int(replicates or 1))
        meta: Dict[str, Any] = {"method": method, "center_points": center_points, "replicates": replicates}

        if method == "full_factorial":
            grid = self._full_factorial(factors)
        elif method == "fractional_factorial":
            grid = self._fractional_factorial(factors)
        elif method == "taguchi":
            grid = self._taguchi(factors)
        elif method == "plackett_burman":
            grid = self._plackett_burman(factors)
        elif method == "central_composite" or method == "response_surface":
            grid = self._central_composite(factors, center_points)
        elif method == "box_behnken":
            grid = self._box_behnken(factors, center_points)
        elif method in {"sequential", "bayesian_adaptive", "bayesian_optimization"}:
            grid = self._full_factorial(factors)
            meta["note"] = "Placeholder for adaptive DOE. Generate initial grid only."
        else:
            raise ValueError(f"Unsupported DOE method: {method}")

        if center_points > 0 and method in {
            "full_factorial",
            "fractional_factorial",
            "taguchi",
            "plackett_burman",
            "sequential",
            "bayesian_adaptive",
            "bayesian_optimization",
        }:
            center = []
            for f in factors:
                if f.levels:
                    center.append(f.levels[0])
                else:
                    center.append((f.low + f.high) / 2)
            center_df = pd.DataFrame([center] * center_points, columns=[f.name for f in factors])
            grid = pd.concat([grid, center_df], ignore_index=True)

        if replicates > 1:
            grid = pd.concat([grid] * replicates, ignore_index=True)

        grid.insert(0, "run_id", range(1, len(grid) + 1))
        meta["runs"] = int(len(grid))
        return {"matrix": grid.to_dict(orient="records"), "columns": list(grid.columns), "meta": meta}

    def _full_factorial(self, factors: List[FactorSpec]) -> pd.DataFrame:
        levels = [self._factor_levels(f) for f in factors]
        grid = np.array(np.meshgrid(*levels)).T.reshape(-1, len(factors))
        return pd.DataFrame(grid, columns=[f.name for f in factors])

    def _fractional_factorial(self, factors: List[FactorSpec]) -> pd.DataFrame:
        if fracfact is None:
            raise RuntimeError("pyDOE2 not available")
        gen = " ".join([chr(ord("A") + i) for i in range(len(factors))])
        design = fracfact(gen)
        return self._decode_two_level_design(design, factors)

    def _taguchi(self, factors: List[FactorSpec]) -> pd.DataFrame:
        if oa_design is None:
            raise RuntimeError("pyDOE2 not available")
        oa = oa_design(2, len(factors))
        return self._decode_two_level_design(oa, factors)

    def _plackett_burman(self, factors: List[FactorSpec]) -> pd.DataFrame:
        if pbdesign is None:
            raise RuntimeError("pyDOE2 not available")
        design = pbdesign(len(factors))
        return self._decode_two_level_design(design, factors)

    def _central_composite(self, factors: List[FactorSpec], center_points: int) -> pd.DataFrame:
        if ccdesign is None:
            raise RuntimeError("pyDOE2 not available")
        design = ccdesign(len(factors), center=(center_points, center_points))
        return self._decode_ccd_design(design, factors)

    def _box_behnken(self, factors: List[FactorSpec], center_points: int) -> pd.DataFrame:
        if bbdesign is None:
            raise RuntimeError("pyDOE2 not available")
        design = bbdesign(len(factors), center=center_points)
        return self._decode_ccd_design(design, factors)

    def _factor_levels(self, factor: FactorSpec) -> List[Any]:
        if factor.levels:
            return factor.levels
        if factor.low is None or factor.high is None:
            raise ValueError(f"Factor {factor.name} missing low/high")
        return [factor.low, factor.high]

    def _decode_two_level_design(self, design: np.ndarray, factors: List[FactorSpec]) -> pd.DataFrame:
        rows = []
        for row in design:
            record = {}
            for idx, f in enumerate(factors):
                if f.levels:
                    record[f.name] = f.levels[0] if row[idx] == -1 else f.levels[-1]
                else:
                    record[f.name] = f.low if row[idx] == -1 else f.high
            rows.append(record)
        return pd.DataFrame(rows)

    def _decode_ccd_design(self, design: np.ndarray, factors: List[FactorSpec]) -> pd.DataFrame:
        rows = []
        for row in design:
            record = {}
            for idx, f in enumerate(factors):
                if f.levels:
                    record[f.name] = f.levels[0] if row[idx] <= 0 else f.levels[-1]
                else:
                    center = (f.low + f.high) / 2
                    span = (f.high - f.low) / 2
                    record[f.name] = center + (row[idx] * span)
            rows.append(record)
        return pd.DataFrame(rows)
