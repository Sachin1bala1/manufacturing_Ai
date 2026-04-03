import pandas as pd

from predictive_maintenance.doe_validation.statistical_engine import StatisticalEngine


def test_statistical_engine_basic():
    df = pd.DataFrame({
        "Temperature": [120, 120, 180, 180],
        "Speed": [5, 15, 5, 15],
        "Response": [10, 12, 13, 17],
    })
    engine = StatisticalEngine()
    result = engine.analyze(df, factors=["Temperature", "Speed"], response="Response", include_interactions=False)
    assert "model_summary" in result
    assert "anova_type2" in result
