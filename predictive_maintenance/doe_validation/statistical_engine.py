"""Deterministic DOE statistical engine (validation-grade)."""

from __future__ import annotations

from typing import Dict, Any, List

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.stats.diagnostic import het_breuschpagan
from statsmodels.stats.stattools import durbin_watson


class StatisticalEngine:
    """ANOVA, regression, RSM, and diagnostics."""

    def analyze(
        self,
        df: pd.DataFrame,
        factors: List[str],
        response: str,
        include_interactions: bool = True,
    ) -> Dict[str, Any]:
        formula = self._build_formula(factors, response, include_interactions)
        model = smf.ols(formula, data=df).fit()

        anova2 = sm.stats.anova_lm(model, typ=2).reset_index().rename(columns={"index": "term"})
        try:
            anova3 = sm.stats.anova_lm(model, typ=3).reset_index().rename(columns={"index": "term"})
        except Exception:
            anova3 = pd.DataFrame()

        # Main effects and interactions
        main_effects = {f: df.groupby(f)[response].mean().reset_index().to_dict(orient="records") for f in factors}

        # Model adequacy tests
        shapiro_p = stats.shapiro(model.resid)[1] if len(model.resid) >= 3 else None
        bp_test = het_breuschpagan(model.resid, model.model.exog)
        dw = durbin_watson(model.resid)

        diagnostics = {
            "shapiro_p": float(shapiro_p) if shapiro_p is not None else None,
            "breusch_pagan_p": float(bp_test[1]) if bp_test else None,
            "durbin_watson": float(dw) if dw is not None else None,
        }

        return {
            "formula": formula,
            "model_summary": {
                "r2": float(model.rsquared),
                "adj_r2": float(model.rsquared_adj),
                "rmse": float(np.sqrt(np.mean(model.resid ** 2))),
                "aic": float(model.aic),
                "bic": float(model.bic),
            },
            "anova_type2": anova2.to_dict(orient="records"),
            "anova_type3": anova3.to_dict(orient="records"),
            "main_effects": main_effects,
            "coefficients": [
                {
                    "term": term,
                    "coef": float(model.params[term]),
                    "stderr": float(model.bse[term]) if term in model.bse else None,
                    "p_value": float(model.pvalues[term]) if term in model.pvalues else None,
                }
                for term in model.params.index
            ],
            "diagnostics": diagnostics,
        }

    def _build_formula(self, factors: List[str], response: str, include_interactions: bool) -> str:
        terms = list(factors)
        if include_interactions:
            for i in range(len(factors)):
                for j in range(i + 1, len(factors)):
                    terms.append(f"{factors[i]}:{factors[j]}")
        return f"{response} ~ " + " + ".join(terms)
