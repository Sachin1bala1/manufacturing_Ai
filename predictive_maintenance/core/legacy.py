"""
Predictive Maintenance API - Main FastAPI Application

This is a production-grade predictive maintenance system that uses deterministic
engineering logic to assess asset health and recommend maintenance actions.

Endpoints:
- POST /upload: Upload CSV files containing sensor data and maintenance logs
- GET /risk_summary: Get risk assessment summary for all assets

Engineering Logic:
- No machine learning - uses established industrial standards and rules
- Deterministic risk scoring based on severity, persistence, and rate of change
- Designed for integration with plant maintenance management systems
"""

import os
import json
import tempfile
import base64
import io
import shutil
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any, Tuple
from pathlib import Path
import logging
import subprocess
import uuid
import time
import sys
import textwrap
import pandas as pd
import numpy as np

from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks, Form
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
from contextlib import asynccontextmanager
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
import httpx
try:
    import duckdb  # type: ignore
except Exception:  # pragma: no cover - optional runtime dependency
    duckdb = None

from ..models.data_models import (
    UploadResponse, RiskSummaryResponse, APIError,
    AssetType, SensorDataPoint, MaintenanceLog,
    CopilotContextRequest, CopilotQueryRequest, CopilotResponse,
    ComparisonCopilotContextRequest, ComparisonCopilotQueryRequest,
    AnalyzerCopilotContextRequest, AnalyzerCopilotQueryRequest, AnalyzerCopilotContextResponse,
    ScriptRunRequest, ScriptRunResponse,
    TimeNormalizationRequest, TimeNormalizationResponse,
    AgentRecommendation, OperatorConfirmationRequest,
    TimeRecommendationRequest, ExecutionPolicyDecision,
    BatchUploadResponse, FileAnalysisSummary
)
from ..ingestion.ingestion import DataIngestionService
from ..baseline.baseline import BaselineService
from ..rules.rules import RulesEngine
from ..risk_scoring.risk_scoring import RiskScoringService
from ..reports.reports import ReportsService
from ..copilot.copilot import CopilotService
from ..agent.time_resolution_agent import TimeResolutionAgent
from ..policy.execution_policy import evaluate_execution_policy
from ..time_intelligence.time_normalizer import normalize_time
from ..config.env import load_environment, validate_gemini_key
from ..comparison.reports import ComparisonReportStore, build_response
from ..comparison.pipeline import run_comparison
from ..comparison.compare_copilot import CompareCopilotService
from ..analysis_engine.analyzer_copilot import AnalyzerCopilotService
from ..agents.script_runner import run_python_script
from ..doe.report_store import DOEReportStore
from ..doe.pipeline import run_doe_comparison
from ..doe.models import DOEUploadResponse
from ..doe_wizard import Factor as WizardFactor, generate_design, analyze_results
from ..analysis_engine.dataset_profiler import profile_dataset, load_dataset
from ..analysis_engine.analysis_planner import plan as analyzer_plan
from ..analysis_engine.analysis_planner import revise_plan as analyzer_revise_plan
from ..analysis_engine.execution_engine import run_execution as analyzer_execute
from ..analysis_engine.validation_agent import validate_results as analyzer_validate
from ..analysis_engine.confidence_engine import compute_confidence as analyzer_confidence
from ..analysis_engine.report_builder import build_report as analyzer_build_report
from ..analysis_engine.explanation_agent import explain as analyzer_explain
from ..analysis_engine.error_recovery_agent import suggest_fix as analyzer_recover


_DOE_TUTOR_LAST_429: float = 0.0
_DOE_TUTOR_CACHE: Dict[str, Dict[str, Any]] = {}
_DOE_TUTOR_CACHE_TTL_SEC = 600
_DOE_TUTOR_COPILOT = CompareCopilotService()

def _clean_dataframe_for_analysis(df: pd.DataFrame) -> Dict[str, Any]:
    """Remove any rows containing NaN/inf and return cleaned df with stats."""
    original_rows = int(df.shape[0])
    df = df.copy()
    # Coerce mostly-numeric columns to numeric before cleaning
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]):
            continue
        numeric = pd.to_numeric(df[col], errors="coerce")
        non_null = int(numeric.notna().sum())
        if non_null >= max(3, int(0.7 * len(df))):
            df[col] = numeric
    df = df.replace([np.inf, -np.inf], np.nan)
    df_clean = df.dropna(how="any")
    cleaned_rows = int(df_clean.shape[0])
    dropped_rows = original_rows - cleaned_rows
    return {
        "df": df_clean,
        "original_rows": original_rows,
        "cleaned_rows": cleaned_rows,
        "dropped_rows": dropped_rows,
    }


def _sanitize_jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _sanitize_jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_jsonable(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
    if isinstance(value, float):
        if np.isnan(value) or np.isinf(value):
            return None
    return value


def _read_dataframe_from_upload(upload_file: UploadFile) -> pd.DataFrame:
    suffix = Path(upload_file.filename or "").suffix.lower()
    with tempfile.TemporaryDirectory() as temp_dir:
        path = Path(temp_dir) / f"upload{suffix}"
        path.write_bytes(upload_file.file.read())
        if suffix in {".xlsx", ".xls"}:
            return pd.read_excel(path)
        return pd.read_csv(path)


def _numeric_cols(df: pd.DataFrame) -> List[str]:
    return [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]


def _compute_driver_scores(df: pd.DataFrame, target_col: str, top_k: int = 8) -> List[Dict[str, Any]]:
    if target_col not in df.columns:
        raise ValueError(f"Target column '{target_col}' not found.")
    if not pd.api.types.is_numeric_dtype(df[target_col]):
        series = pd.to_numeric(df[target_col], errors="coerce")
    else:
        series = df[target_col]
    work = df.copy()
    work[target_col] = series
    work = work.replace([np.inf, -np.inf], np.nan).dropna(subset=[target_col])
    if len(work) < 5:
        return []

    scores: List[Dict[str, Any]] = []
    for col in _numeric_cols(work):
        if col == target_col:
            continue
        best_abs = 0.0
        best_lag = 0
        best_corr = 0.0
        for lag in range(0, 6):
            shifted = work[col].shift(lag)
            valid = pd.DataFrame({"x": shifted, "y": work[target_col]}).dropna()
            if len(valid) < 5:
                continue
            corr = float(valid["x"].corr(valid["y"]))
            if np.isnan(corr):
                continue
            if abs(corr) > best_abs:
                best_abs = abs(corr)
                best_corr = corr
                best_lag = lag
        if best_abs > 0:
            scores.append({
                "variable": col,
                "importance": round(best_abs, 4),
                "corr": round(best_corr, 4),
                "best_lag": best_lag,
            })
    scores.sort(key=lambda x: x["importance"], reverse=True)
    return scores[:top_k]


def _compute_drift(df: pd.DataFrame, window_size: int = 50, baseline_size: int = 200) -> Dict[str, Any]:
    numeric = _numeric_cols(df)
    if not numeric:
        return {"drift_score": 0.0, "columns": [], "warning": "No numeric columns."}
    baseline = df[numeric].head(max(10, baseline_size))
    recent = df[numeric].tail(max(10, window_size))
    rows = []
    for col in numeric:
        b = pd.to_numeric(baseline[col], errors="coerce").dropna()
        r = pd.to_numeric(recent[col], errors="coerce").dropna()
        if len(b) < 3 or len(r) < 3:
            continue
        b_mean = float(b.mean())
        r_mean = float(r.mean())
        b_std = float(b.std()) if float(b.std()) > 1e-9 else 1e-9
        mean_shift_sigma = abs(r_mean - b_mean) / b_std
        std_ratio = float((r.std() + 1e-9) / (b.std() + 1e-9))
        rows.append({
            "column": col,
            "baseline_mean": round(b_mean, 4),
            "recent_mean": round(r_mean, 4),
            "mean_shift_sigma": round(float(mean_shift_sigma), 4),
            "std_ratio": round(std_ratio, 4),
        })
    rows.sort(key=lambda x: x["mean_shift_sigma"], reverse=True)
    score = float(np.mean([min(3.0, r["mean_shift_sigma"]) / 3.0 for r in rows])) if rows else 0.0
    return {
        "drift_score": round(score, 4),
        "columns": rows[:20],
        "top_drift_columns": [r["column"] for r in rows[:5]],
    }


def _simulate_twin_once(nodes: List[Any], edges: List[Any], scenario: Optional[Any] = None) -> Dict[str, Any]:
    node_map = {n.id: n.model_copy(deep=True) for n in nodes}
    if scenario:
        for node_id, change in (scenario.changes or {}).items():
            if node_id in node_map:
                node = node_map[node_id]
                for key, value in change.items():
                    if hasattr(node, key):
                        setattr(node, key, float(value))
    incoming: Dict[str, List[TwinEdge]] = {}
    for e in edges:
        incoming.setdefault(e.target, []).append(e)

    outputs: Dict[str, float] = {}
    for _ in range(max(1, len(nodes))):
        for node in node_map.values():
            base = float(node.setpoint or 0.0) + float(node.bias or 0.0)
            input_signal = 0.0
            for edge in incoming.get(node.id, []):
                input_signal += float(outputs.get(edge.source, float(node_map.get(edge.source, TwinNode(id=edge.source)).setpoint or 0.0))) * float(edge.weight)
            value = base + float(node.gain or 1.0) * input_signal
            if node.min_value is not None:
                value = max(value, float(node.min_value))
            if node.max_value is not None:
                value = min(value, float(node.max_value))
            outputs[node.id] = float(value)
    sinks = {n.id for n in node_map.values()} - {e.source for e in edges}
    sink_outputs = {k: v for k, v in outputs.items() if k in sinks}
    return {"outputs": outputs, "sink_outputs": sink_outputs}


def _doe_tutor_fallback(question: str, context: Dict[str, Any]) -> str:
    q = (question or "").strip().lower()
    factors = context.get("factors") or []
    factor_names = [f.get("name") for f in factors if isinstance(f, dict) and f.get("name")]
    if "most impact" in q or "most important" in q or "impact" in q:
        base = (
            "To find which factor has the most impact, start with a main-effects plot "
            "and an ANOVA table. The factor with the largest main-effect change and "
            "the lowest p-value typically has the strongest impact. "
            "Also check interaction plots because a factor can look small alone but "
            "be important in combination."
        )
        if factor_names:
            base += f" Your current factors are: {', '.join(factor_names)}."
        return base
    if "interaction" in q:
        return (
            "Interactions mean the effect of one factor depends on another. "
            "Check interaction plots or include interaction terms in the model. "
            "If lines cross in an interaction plot, that’s a strong interaction."
        )
    if "anova" in q:
        return (
            "ANOVA tests whether factor effects are statistically significant. "
            "Look at p-values: below 0.05 is typically significant. "
            "If the model has few rows, reduce terms or add replicates."
        )
    return (
        "I’m temporarily rate-limited from the AI model. "
        "For DOE questions, use main-effects plots, interaction plots, and ANOVA. "
        "If you want a precise answer, provide the response column and factor levels."
    )




def _run_budget_from_payload(payload: Dict[str, Any]) -> int:
    run_budget = payload.get("run_budget")
    if isinstance(run_budget, (int, float)) and int(run_budget) > 0:
        return int(run_budget)
    budget = str(payload.get("budget") or "medium").strip().lower()
    if budget in {"very_low", "tiny"}:
        return 8
    if budget in {"low", "tight"}:
        return 16
    if budget in {"high"}:
        return 64
    if budget in {"very_high"}:
        return 128
    return 32


def _as_bool_from_text(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in {"1", "true", "yes", "y", "high", "expected"}:
        return True
    if text in {"0", "false", "no", "n", "low", "none", "unexpected"}:
        return False
    return default


def _deterministic_doe_recommend(payload: Dict[str, Any]) -> Dict[str, Any]:
    k = max(1, int(payload.get("factors") or 1))
    goal = str(payload.get("goal") or "").strip().lower()
    run_budget = _run_budget_from_payload(payload)
    full_runs = int(2 ** k)

    interaction_expected = _as_bool_from_text(payload.get("interactions"), default=False)
    continuous = bool(payload.get("continuous", True))
    nonlinearity = _as_bool_from_text(payload.get("nonlinearity"), default=False)
    noise_high = _as_bool_from_text(payload.get("noise"), default=False)
    user_level = str(payload.get("skill_level") or "beginner").strip().lower()

    very_small_budget = run_budget <= max(8, 2 * k)
    if goal in {"screening", "screen", "explore unknowns", "discovery"}:
        if k > 12 or run_budget < int(2 ** max(1, k - 1)):
            method = "plackett_burman"
            reason = "Screening many factors under tight run budget favors Plackett-Burman."
        else:
            method = "fractional_factorial"
            reason = "Screening with feasible run budget favors fractional factorial."
    elif goal in {"modeling", "understanding", "physics"}:
        if full_runs <= run_budget:
            method = "full_factorial"
            reason = "Run budget supports full factorial, enabling complete interaction visibility."
        else:
            method = "fractional_factorial"
            reason = "Modeling goal with constrained runs requires fractional factorial (targeting high resolution)."
    elif goal in {"optimization", "optimize", "maximize yield"}:
        if continuous:
            if nonlinearity:
                method = "response_surface"
                reason = "Continuous factors with expected curvature call for response surface DOE (CCD/Box-Behnken)."
            else:
                method = "full_factorial" if full_runs <= run_budget else "fractional_factorial"
                reason = "Optimization with mostly linear behavior can start with factorial + center points."
        else:
            method = "taguchi"
            reason = "Discrete-factor optimization aligns with Taguchi orthogonal-array strategy."
    else:
        method = "fractional_factorial"
        reason = "Defaulting to fractional factorial for balanced information vs run count."

    if noise_high and method != "bayesian_optimization":
        method = "taguchi"
        reason = "High noise environment prioritizes robust Taguchi design."

    if very_small_budget and goal not in {"screening", "screen", "explore unknowns", "discovery"}:
        method = "bayesian_optimization"
        reason = "Run budget is extremely small, so adaptive Bayesian DOE maximizes knowledge per run."

    return {
        "method": method,
        "reason": reason,
        "plain_english": reason,
        "decision_trace": {
            "factors": k,
            "run_budget": run_budget,
            "full_factorial_runs": full_runs,
            "goal": goal,
            "interaction_expected": interaction_expected,
            "continuous": continuous,
            "nonlinearity": nonlinearity,
            "noise_high": noise_high,
            "user_level": user_level,
        },
    }


def _build_doe_summary(analysis: Dict[str, Any]) -> str:
    model = analysis.get("model_summary", {}) or {}
    r2 = model.get("r2")
    adj = model.get("adj_r2")
    coeffs = analysis.get("regression", {}).get("coefficients", [])
    top = sorted([c for c in coeffs if isinstance(c, dict) and c.get("term")], key=lambda c: abs(c.get("coef") or 0), reverse=True)
    top_terms = ", ".join([f"{c['term']} ({c['coef']:.3g})" for c in top[:3]]) if top else "Not enough data for coefficients."
    parts = []
    if r2 is not None:
        parts.append(f"Model fit R?={r2:.3f}" + (f", Adj R?={adj:.3f}" if adj is not None else ""))
    if top_terms:
        parts.append(f"Top effects by magnitude: {top_terms}.")
    warnings = analysis.get("warnings") or []
    if warnings:
        parts.append(f"Warnings: {', '.join(warnings)}")
    return " ".join(parts) if parts else "Summary unavailable."


def _build_doe_plot_explanations(analysis: Dict[str, Any]) -> Dict[str, str]:
    explanations: Dict[str, str] = {}
    if analysis.get("main_effects"):
        explanations["main_effects"] = (
            "Main effects show how the response changes across factor levels. "
            "The larger the spread between levels, the stronger the factor impact."
        )
    if analysis.get("anova"):
        explanations["anova"] = (
            "ANOVA highlights which terms are statistically significant. "
            "Lower p-values indicate stronger evidence that a factor affects the response."
        )
    correlation = analysis.get("correlation") or {}
    if correlation:
        explanations["correlation"] = (
            "Correlation heatmap shows linear relationships between numeric factors and the response. "
            "Large absolute values (close to 1) indicate stronger linear relationships; near 0 suggests weak linear association."
        )
    regression = analysis.get("regression") or {}
    if regression:
        explanations["regression"] = (
            "Predicted vs actual points should cluster around the 45? line. Wide scatter indicates model error or missing terms."
        )
    diagnostics = analysis.get("diagnostics") or {}
    if diagnostics.get("residuals_vs_fitted"):
        explanations["residuals_vs_fitted"] = (
            "Residuals should be randomly scattered around zero without patterns. Curvature or funnels indicate nonlinearity or non-constant variance."
        )
    if diagnostics.get("qq"):
        explanations["qq"] = (
            "Q-Q plot should be close to a straight line if residuals are approximately normal. Strong bends suggest non-normal errors."
        )
    if diagnostics.get("leverage"):
        explanations["leverage"] = (
            "Points with high leverage and large Cook's distance can unduly influence the model. Investigate those runs for errors or special causes."
        )
    return explanations
def _doe_tutor_cache_key(question: str, context: Dict[str, Any]) -> str:
    payload = json.dumps({"q": question, "c": context}, default=str, sort_keys=True)
    return payload


def _extract_doe_tutor_answer(raw: Any, parsed: Optional[Dict[str, Any]]) -> str:
    """Extract plain answer text from model output, including malformed JSON."""
    if isinstance(parsed, dict):
        direct = parsed.get("answer") or parsed.get("summary")
        if isinstance(direct, str) and direct.strip():
            return direct.strip()

    text = str(raw or "").strip()
    if not text:
        return ""

    if "```" in text:
        text = text.replace("```json", "```").replace("```JSON", "```")
        blocks = [block.strip() for block in text.split("```") if block.strip()]
        candidate_block = next((block for block in blocks if block.startswith("{") or '"answer"' in block), None)
        if candidate_block:
            text = candidate_block

    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            value = obj.get("answer") or obj.get("summary")
            if isinstance(value, str) and value.strip():
                return value.strip()
    except Exception:
        pass

    key_idx = text.find('"answer"')
    if key_idx == -1:
        key_idx = text.find("'answer'")
    if key_idx != -1:
        colon_idx = text.find(":", key_idx)
        if colon_idx != -1:
            i = colon_idx + 1
            while i < len(text) and text[i].isspace():
                i += 1
            if i < len(text) and text[i] in {'"', "'"}:
                quote = text[i]
                i += 1
                escaped = False
                out: List[str] = []
                while i < len(text):
                    ch = text[i]
                    if escaped:
                        if ch == "n":
                            out.append("\n")
                        elif ch == "t":
                            out.append("\t")
                        elif ch in {'"', "'", "\\"}:
                            out.append(ch)
                        else:
                            out.append(ch)
                        escaped = False
                        i += 1
                        continue
                    if ch == "\\":
                        escaped = True
                        i += 1
                        continue
                    if ch == quote:
                        break
                    out.append(ch)
                    i += 1
                value = "".join(out).strip()
                if value:
                    return value

    if text.startswith("{") and '"answer"' in text:
        marker = text.find(":")
        if marker != -1:
            stripped = text[marker + 1 :].lstrip().lstrip("\"'").strip()
            if stripped:
                return stripped
    return text


def _looks_truncated_answer(text: str) -> bool:
    trimmed = (text or "").strip()
    if not trimmed:
        return False
    # Heuristic: incomplete tail often indicates token cutoff.
    if trimmed.endswith(("-", "(", "[", "{", ",", ":", "*", "`")):
        return True
    tail = trimmed[-40:].lower()
    if any(token in tail for token in ["confound", "interactio", "main effects (often", "continued"]):
        return True
    if trimmed[-1].isalnum() and not any(trimmed.endswith(ch) for ch in [".", "!", "?", "\"", "'", ")", "]"]):
        return True
    return False
from ..analysis_engine.report_store import AnalyzerReportStore
from ..analysis_engine.models import AnalyzerPlanResponse, AnalyzerRunResponse

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Load environment variables from env if present
load_environment()

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        validate_gemini_key()
    except RuntimeError as exc:
        logger.error(str(exc))
        raise

    logger.info("Starting Predictive Maintenance API")
    logger.info("No machine learning - using deterministic engineering logic")
    yield
    logger.info("Shutting down Predictive Maintenance API")

# Initialize FastAPI app


# Initialize services
ingestion_service = DataIngestionService()
baseline_service = BaselineService()
rules_engine = RulesEngine(baseline_service)
risk_scoring_service = RiskScoringService()
reports_service = ReportsService()
copilot_service = CopilotService()
compare_copilot_service = CompareCopilotService()
analyzer_copilot_service = AnalyzerCopilotService()
time_resolution_agent = TimeResolutionAgent()

# In-memory storage for demo (production would use database)
asset_data_store: Dict[str, List[SensorDataPoint]] = {}
maintenance_data_store: Dict[str, List[MaintenanceLog]] = {}
last_assessment_store: Dict[str, Any] = {}
ingestion_report_store: Dict[str, Dict[str, Any]] = {}
operator_confirmation_store: List[Dict[str, Any]] = []
comparison_report_store = ComparisonReportStore()
comparison_job_store: Dict[str, Dict[str, Any]] = {}
doe_report_store = DOEReportStore()
doe_agent_log_store: Dict[str, List[Dict[str, Any]]] = {}
analyzer_report_store = AnalyzerReportStore()
industrial_stream_store: Dict[str, Dict[str, Any]] = {}

DEFAULT_MODEL_CANDIDATES = [
    "gemini-2.5-flash",
    "gemini-flash-latest",
    "gemini-2.5-pro",
    "gemini-pro-latest",
]
HIGHSIZE_MAX_PAGE = 10000


class AnalyzeRequest(BaseModel):
    question: str
    sessionId: str
    requestType: str = "user"
    history: List[Dict[str, Any]] = Field(default_factory=list)


class GroundedInsightRequest(BaseModel):
    question: str
    sessionId: str


class SessionMarkRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    marked_rows: List[int] = Field(default_factory=list, validation_alias=AliasChoices("marked_rows", "markedRows"))


class SessionEditRequest(BaseModel):
    edits: List[Dict[str, Any]] = Field(default_factory=list)


class SessionFormulaRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    formula: str
    target_column: Optional[str] = Field(default=None, validation_alias=AliasChoices("target_column", "targetColumn"))
    new_column_name: Optional[str] = Field(default=None, validation_alias=AliasChoices("new_column_name", "newColumnName"))


class ExecPythonRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    code: str
    sessionId: str = Field(validation_alias=AliasChoices("sessionId", "session_id"))


class GeneratePptxRequest(BaseModel):
    slides: List[Dict[str, Any]] = Field(default_factory=list)


class ContactRequest(BaseModel):
    firstName: str
    lastName: str
    email: str
    phone: Optional[str] = None
    company: Optional[str] = None
    industry: Optional[str] = None
    subject: str
    message: str
    newsletter: Optional[bool] = False


class DOEWizardFactor(BaseModel):
    name: str
    low: Optional[float] = None
    high: Optional[float] = None
    levels: Optional[List[Any]] = None


class DOEWizardRecommendRequest(BaseModel):
    goal: str
    factors: int
    budget: Optional[str] = "medium"
    skill_level: Optional[str] = "beginner"
    interactions: Optional[str] = "medium"
    nonlinearity: Optional[str] = "medium"
    run_budget: Optional[int] = None
    continuous: Optional[bool] = True
    noise: Optional[str] = "low"


class DOEWizardDesignRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    method: str = Field(validation_alias=AliasChoices("method", "design_type"))
    factors: List[DOEWizardFactor]
    center_points: Optional[int] = 0
    replicates: Optional[int] = 1


class DOEWizardAnalyzeRequest(BaseModel):
    response_column: str
    factors: List[DOEWizardFactor]


class EnterpriseAgentContext(BaseModel):
    comparison_report_id: Optional[str] = None
    analyzer_report_id: Optional[str] = None
    doe_report_id: Optional[str] = None
    objective: Optional[str] = None
    notes: Optional[str] = None


class ActionAgentRequest(EnterpriseAgentContext):
    horizon_days: int = Field(default=14, ge=1, le=180)
    constraints: List[str] = Field(default_factory=list)


class RootCauseAgentRequest(EnterpriseAgentContext):
    symptom: str = Field(default="")
    role: str = Field(default="engineer")


class DoeOrchestratorRequest(EnterpriseAgentContext):
    max_additional_runs: int = Field(default=6, ge=1, le=30)
    confidence_target: float = Field(default=0.85, ge=0.5, le=0.99)
    safety_constraints: List[str] = Field(default_factory=list)


class AnalyzerPlanReviseRequest(BaseModel):
    profile: Dict[str, Any]
    current_plan: Dict[str, Any]
    instruction: str
    history: List[Dict[str, str]] = Field(default_factory=list)


class PrescriptiveRecommendationRequest(BaseModel):
    stream_id: str
    target_col: str
    objective: str = Field(default="maximize")
    controllable_vars: List[str] = Field(default_factory=list)
    constraints: Dict[str, Dict[str, float]] = Field(default_factory=dict)


class TwinNode(BaseModel):
    id: str
    label: Optional[str] = None
    node_type: Optional[str] = "process"
    setpoint: Optional[float] = 0.0
    gain: Optional[float] = 1.0
    bias: Optional[float] = 0.0
    min_value: Optional[float] = None
    max_value: Optional[float] = None


class TwinEdge(BaseModel):
    source: str
    target: str
    weight: float = 1.0


class TwinScenario(BaseModel):
    name: str
    changes: Dict[str, Dict[str, float]] = Field(default_factory=dict)


class TwinSimulationRequest(BaseModel):
    nodes: List[TwinNode]
    edges: List[TwinEdge] = Field(default_factory=list)
    scenarios: List[TwinScenario] = Field(default_factory=list)


def _validate_enterprise_context(payload: EnterpriseAgentContext) -> None:
    if not payload.comparison_report_id and not payload.analyzer_report_id and not payload.doe_report_id:
        raise HTTPException(
            status_code=400,
            detail="At least one report id is required (comparison_report_id, analyzer_report_id, or doe_report_id).",
        )


def _build_enterprise_context(payload: EnterpriseAgentContext) -> Dict[str, Any]:
    context: Dict[str, Any] = {
        "objective": payload.objective or "",
        "notes": payload.notes or "",
    }

    if payload.comparison_report_id:
        report = comparison_report_store.get(payload.comparison_report_id)
        if not report:
            raise HTTPException(status_code=404, detail=f"Comparison report not found: {payload.comparison_report_id}")
        report_dump = _sanitize_jsonable(report.model_dump(mode="python"))
        signal_rows = report_dump.get("signal_comparison", [])[:20]
        aligned_series = (report_dump.get("raw_metadata", {}) or {}).get("aligned_series", {}) or {}
        trimmed_series = {
            key: values[:200] if isinstance(values, list) else []
            for key, values in aligned_series.items()
        }
        context["comparison"] = {
            "report_id": report.report_id,
            "summary": report_dump.get("comparison_summary", {}),
            "signals": signal_rows,
            "aligned_series": trimmed_series,
        }

    if payload.analyzer_report_id:
        report = analyzer_report_store.get(payload.analyzer_report_id)
        if not report:
            raise HTTPException(status_code=404, detail=f"Analyzer report not found: {payload.analyzer_report_id}")
        report_dump = _sanitize_jsonable(report.model_dump(mode="python"))
        statistics = (report_dump.get("results", {}) or {}).get("statistics", {})
        context["analyzer"] = {
            "report_id": report.report_id,
            "summary": (report_dump.get("explanation", {}) or {}).get("summary", ""),
            "warnings": report_dump.get("warnings", [])[:12],
            "assumptions": report_dump.get("assumptions", [])[:12],
            "statistics": statistics,
            "confidence": report_dump.get("confidence", {}),
        }

    if payload.doe_report_id:
        report = doe_report_store.get(payload.doe_report_id)
        if not report:
            raise HTTPException(status_code=404, detail=f"DOE report not found: {payload.doe_report_id}")
        report_dump = _sanitize_jsonable(report.model_dump(mode="python"))
        context["doe"] = {
            "report_id": report.report_id,
            "context": report_dump.get("context", {}),
            "verdict": report_dump.get("verdict", ""),
            "confidence": report_dump.get("confidence", {}),
            "comparison_table": report_dump.get("comparison_table", [])[:25],
            "recommendations": (report_dump.get("engineering_interpretation", {}) or {}).get("recommended_actions", []),
        }

    return context


def _enterprise_llm_json(prompt: str) -> Optional[Dict[str, Any]]:
    try:
        raw = _generate_with_fallback(prompt)
        parsed = compare_copilot_service._parse_model_response(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        return None
    return None


def _fallback_action_plan(context: Dict[str, Any], horizon_days: int, constraints: List[str]) -> Dict[str, Any]:
    actions: List[Dict[str, Any]] = []
    signals = ((context.get("comparison") or {}).get("signals") or [])
    top = sorted(
        [s for s in signals if isinstance(s, dict)],
        key=lambda s: abs(float(((s.get("deviation_metrics") or {}).get("percent_delta") or 0))),
        reverse=True,
    )[:3]

    for idx, signal in enumerate(top, start=1):
        signal_name = str(signal.get("signal_name") or f"signal_{idx}")
        delta = (signal.get("deviation_metrics") or {}).get("percent_delta")
        actions.append(
            {
                "action_id": f"A{idx}",
                "title": f"Stabilize {signal_name}",
                "owner_role": "reliability_engineer" if idx == 1 else "maintenance_technician",
                "due_days": min(horizon_days, 3 * idx),
                "priority": "high" if idx == 1 else "medium",
                "expected_impact": f"Reduce {signal_name} deviation by 20-40%",
                "kpis": [f"{signal_name} mean shift", f"{signal_name} std deviation", "Alarm count"],
                "rationale": f"Observed delta {delta}% vs baseline.",
            }
        )

    if not actions:
        actions.append(
            {
                "action_id": "A1",
                "title": "Run focused data validation and process walkdown",
                "owner_role": "process_engineer",
                "due_days": min(horizon_days, 2),
                "priority": "high",
                "expected_impact": "Improve confidence in corrective actions",
                "kpis": ["Data completeness", "Signal stability index", "Unplanned downtime"],
                "rationale": "No clear dominant deviation available in current context.",
            }
        )

    monitoring_plan = [
        "Track KPI trend every shift for first 72 hours.",
        "Trigger escalation if deviation exceeds 2 sigma band.",
        "Close action only after two consecutive stable windows.",
    ]
    if constraints:
        monitoring_plan.append(f"Operational constraints considered: {', '.join(constraints[:6])}")

    return {
        "summary": "Action plan generated from current engineering context.",
        "actions": actions,
        "monitoring_plan": monitoring_plan,
        "python_script": None,
        "llm_used": False,
    }


def _fallback_root_cause(context: Dict[str, Any], symptom: str, role: str) -> Dict[str, Any]:
    signals = ((context.get("comparison") or {}).get("signals") or [])
    sorted_signals = sorted(
        [s for s in signals if isinstance(s, dict)],
        key=lambda s: abs(float(((s.get("deviation_metrics") or {}).get("z_score_vs_baseline") or 0))),
        reverse=True,
    )

    hypotheses: List[Dict[str, Any]] = []
    for idx, signal in enumerate(sorted_signals[:3], start=1):
        signal_name = str(signal.get("signal_name") or f"signal_{idx}")
        severity = str(signal.get("severity") or "unknown")
        hypotheses.append(
            {
                "rank": idx,
                "hypothesis": f"{signal_name} process drift is driving the observed symptom.",
                "confidence": round(max(0.45, 0.9 - idx * 0.15), 2),
                "evidence": [f"Severity: {severity}", f"Deviation metrics: {signal.get('deviation_metrics', {})}"],
                "countermeasures": [
                    f"Verify sensor and calibration for {signal_name}",
                    f"Check recent setpoint/recipe changes affecting {signal_name}",
                ],
            }
        )

    if not hypotheses:
        hypotheses.append(
            {
                "rank": 1,
                "hypothesis": "Data-quality or mapping issue before physical fault.",
                "confidence": 0.55,
                "evidence": ["No dominant statistical driver in context."],
                "countermeasures": ["Validate column mapping", "Re-run ingestion with explicit timestamp mapping"],
            }
        )

    nodes = [{"id": "symptom", "label": symptom or "Observed process deviation", "type": "symptom"}]
    edges = []
    for h in hypotheses:
        node_id = f"h{h['rank']}"
        nodes.append({"id": node_id, "label": h["hypothesis"], "type": "hypothesis"})
        edges.append({"source": "symptom", "target": node_id, "weight": h["confidence"]})

    return {
        "summary": f"Root-cause hypotheses prepared for role: {role}.",
        "causal_graph": {"nodes": nodes, "edges": edges},
        "hypotheses": hypotheses,
        "next_tests": [
            "Run short-window confirmation test on top-ranked signal.",
            "Compare pre/post maintenance interval for persistence.",
            "Validate instrumentation health before mechanical intervention.",
        ],
        "python_script": None,
        "llm_used": False,
    }


def _fallback_doe_orchestrator(
    context: Dict[str, Any],
    max_additional_runs: int,
    confidence_target: float,
    safety_constraints: List[str],
) -> Dict[str, Any]:
    doe_ctx = context.get("doe") or {}
    factors = (doe_ctx.get("context", {}) or {}).get("doe_factors", {}) or {}
    factor_names = list(factors.keys())[:4]
    if not factor_names:
        factor_names = ["Factor_A", "Factor_B"]

    next_runs: List[Dict[str, Any]] = []
    for idx in range(1, min(max_additional_runs, 4) + 1):
        settings = {name: f"test_level_{idx}" for name in factor_names}
        next_runs.append(
            {
                "run_order": idx,
                "settings": settings,
                "expected_learning": "Improve factor-effect certainty and check interactions.",
                "risk_level": "medium" if idx == 1 else "low",
            }
        )

    stop_criteria = [
        f"Stop when confidence score reaches {confidence_target:.2f} or higher.",
        "Stop if no meaningful improvement (<2%) across two consecutive runs.",
        "Stop immediately on safety trigger breach.",
    ]
    if safety_constraints:
        stop_criteria.append(f"Mandatory constraints: {', '.join(safety_constraints[:6])}")

    return {
        "summary": "Sequential DOE run plan generated with guardrails.",
        "go_no_go": "go",
        "recommended_next_runs": next_runs,
        "stop_criteria": stop_criteria,
        "safety_checks": safety_constraints or ["Respect equipment operating envelope and quality release limits."],
        "python_script": None,
        "llm_used": False,
    }

def _get_session_dir(session_id: str) -> Path:
    return Path(tempfile.gettempdir()) / "insight-to-deck" / session_id


def _get_session_meta_path(session_id: str) -> Path:
    return _get_session_dir(session_id) / "meta.json"


def _get_session_parquet_path(session_id: str) -> Path:
    return _get_session_dir(session_id) / "data.parquet"


def _read_session_meta(session_id: str) -> Dict[str, Any]:
    path = _get_session_meta_path(session_id)
    if not path.exists():
        return {"marked_rows": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"marked_rows": []}
        rows = data.get("marked_rows")
        if not isinstance(rows, list):
            data["marked_rows"] = []
        else:
            data["marked_rows"] = [int(r) for r in rows if isinstance(r, (int, float)) and int(r) >= 0]
        return data
    except Exception:
        return {"marked_rows": []}


def _write_session_meta(session_id: str, meta: Dict[str, Any]) -> None:
    session_dir = _get_session_dir(session_id)
    session_dir.mkdir(parents=True, exist_ok=True)
    path = _get_session_meta_path(session_id)
    payload = dict(meta or {})
    rows = payload.get("marked_rows") or []
    payload["marked_rows"] = [int(r) for r in rows if isinstance(r, (int, float)) and int(r) >= 0]
    path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")


def _sync_parquet_from_csv(session_id: str) -> None:
    parquet_path = _get_session_parquet_path(session_id)
    if not parquet_path.exists():
        return
    csv_path = _get_session_dir(session_id) / "data.csv"
    if not csv_path.exists():
        return
    try:
        df = pd.read_csv(csv_path)
        df.to_parquet(parquet_path, index=False)
    except Exception as exc:
        logger.warning(f"[highsize] Parquet sync skipped for session {session_id}: {exc}")


def _query_highsize_page(session_id: str, offset: int, limit: int, stride: int = 1) -> Dict[str, Any]:
    session_dir = _get_session_dir(session_id)
    csv_path = session_dir / "data.csv"
    parquet_path = _get_session_parquet_path(session_id)
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Session data not found.")

    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(HIGHSIZE_MAX_PAGE, int(limit)))
    safe_stride = max(1, int(stride or 1))
    meta = _read_session_meta(session_id)
    marked_rows = set(int(r) for r in (meta.get("marked_rows") or []))

    storage = str(meta.get("storage") or "")
    use_duckdb = duckdb is not None and parquet_path.exists() and storage in {"parquet", "duckdb_parquet"}

    if use_duckdb:
        try:
            with duckdb.connect(database=":memory:") as con:
                total_rows = int(con.execute("SELECT COUNT(*) FROM read_parquet(?)", [str(parquet_path)]).fetchone()[0])
                sampled_total = int(
                    con.execute(
                        "SELECT COUNT(*) FROM (SELECT row_number() OVER() - 1 AS __row_index__ FROM read_parquet(?) t) b WHERE (? <= 1) OR ((__row_index__ % ?) = 0)",
                        [str(parquet_path), safe_stride, safe_stride],
                    ).fetchone()[0]
                )
                query = """
                    WITH base AS (
                        SELECT *, row_number() OVER() - 1 AS __row_index__
                        FROM read_parquet(?)
                    ),
                    sampled AS (
                        SELECT * FROM base
                        WHERE (? <= 1) OR ((__row_index__ % ?) = 0)
                    )
                    SELECT * FROM sampled
                    ORDER BY __row_index__
                    LIMIT ? OFFSET ?
                """
                page_df = con.execute(query, [str(parquet_path), safe_stride, safe_stride, safe_limit, safe_offset]).df()
                if "__row_index__" not in page_df.columns:
                    page_df.insert(0, "__row_index__", range(safe_offset, safe_offset + len(page_df)))
                page_df.insert(1, "__marked__", [int(idx) in marked_rows for idx in page_df["__row_index__"].tolist()])
                columns = [str(c) for c in page_df.columns if c not in {"__row_index__", "__marked__"}]
                page = page_df.fillna("").to_dict(orient="records")
                return {
                    "sessionId": session_id,
                    "offset": safe_offset,
                    "limit": safe_limit,
                    "stride": safe_stride,
                    "totalRows": total_rows,
                    "sampledTotalRows": sampled_total,
                    "columns": columns,
                    "rows": page,
                    "markedRows": sorted(marked_rows),
                    "engine": "duckdb_parquet",
                }
        except Exception as exc:
            logger.warning(f"[highsize] DuckDB paging failed, falling back to pandas: {exc}")

    try:
        df = pd.read_csv(csv_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read session data: {exc}")
    helper_cols = {"__marked__", "__row_index__"}
    for helper in helper_cols:
        if helper in df.columns:
            df = df.drop(columns=[helper])
    total_rows = int(df.shape[0])
    if safe_stride > 1:
        sampled_df = df.iloc[::safe_stride].copy()
    else:
        sampled_df = df
    sampled_total = int(sampled_df.shape[0])
    page_df = sampled_df.iloc[safe_offset : safe_offset + safe_limit].copy()
    base_index = sampled_df.index[safe_offset : safe_offset + len(page_df)].tolist()
    page_df.insert(0, "__row_index__", base_index)
    page_df.insert(1, "__marked__", [int(idx) in marked_rows for idx in base_index])
    page = page_df.fillna("").to_dict(orient="records")
    return {
        "sessionId": session_id,
        "offset": safe_offset,
        "limit": safe_limit,
        "stride": safe_stride,
        "totalRows": total_rows,
        "sampledTotalRows": sampled_total,
        "columns": [str(c) for c in df.columns],
        "rows": page,
        "markedRows": sorted(marked_rows),
        "engine": "pandas_csv",
    }


def determine_asset_type(asset_id: str) -> AssetType:
    """Infer an asset type from the asset identifier when the request omits it."""
    asset_id_lower = asset_id.lower()

    if "motor" in asset_id_lower or "mtr" in asset_id_lower:
        return AssetType.ELECTRIC_MOTOR
    if "pump" in asset_id_lower or "pmp" in asset_id_lower:
        return AssetType.PUMP

    return AssetType.ELECTRIC_MOTOR


def _build_sensor_history(sensor_data: List[SensorDataPoint], limit: int = 200) -> List[Dict[str, Any]]:
    sorted_data = sorted(sensor_data, key=lambda x: x.timestamp)[-limit:]
    return [
        {
            "timestamp": point.timestamp,
            "temperature": point.temperature,
            "vibration": point.vibration,
            "alarm_frequency": point.alarm_frequency,
            "run_hours": point.run_hours,
        }
        for point in sorted_data
    ]


def _build_failure_mode_timeline(failure_mode_assessments, latest_timestamp) -> List[Dict[str, Any]]:
    events = []
    for assessment in failure_mode_assessments:
        indicator_windows = [
            ind.window_hours for ind in assessment.indicators
            if ind.window_hours and ind.status in ("elevated", "critical")
        ]
        window_hours = max(indicator_windows) if indicator_windows else 24
        events.append({
            "failure_mode_id": assessment.failure_mode_id,
            "stage": assessment.stage.value,
            "timestamp": latest_timestamp,
            "description": assessment.explanation,
        })
        if assessment.stage.value in ("mid", "late"):
            events.append({
                "failure_mode_id": assessment.failure_mode_id,
                "stage": "early",
                "timestamp": latest_timestamp - timedelta(hours=window_hours),
                "description": "Early indicators first observed within trend window.",
            })
        if assessment.stage.value == "late":
            events.append({
                "failure_mode_id": assessment.failure_mode_id,
                "stage": "mid",
                "timestamp": latest_timestamp - timedelta(hours=window_hours // 2),
                "description": "Mid-stage persistence established.",
            })
    return sorted(events, key=lambda x: x["timestamp"])


def _build_baseline_bands(asset_baselines) -> Dict[str, Any]:
    bands = {}
    for baseline in asset_baselines:
        bands[baseline.parameter] = {
            "mean": baseline.baseline_metrics.mean,
            "std": baseline.baseline_metrics.std,
        }
    return bands


async def update_risk_assessments() -> None:
    """Background hook retained for route compatibility after the refactor."""
    try:
        logger.info("Starting background risk assessment update")
        logger.info("Background risk assessment update completed")
    except Exception as exc:
        logger.error(f"Background risk assessment update failed: {exc}")


def _format_history_for_prompt(history: List[Dict[str, Any]]) -> str:
    if not history:
        return ""
    trimmed = history[-12:]
    lines: List[str] = []
    for entry in trimmed:
        role = "Assistant" if entry.get("role") == "assistant" else "User"
        content = str(entry.get("content") or "").strip()
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


def _build_model_candidates() -> List[str]:
    env_candidates = [s.strip() for s in os.getenv("GEMINI_MODELS", "").split(",") if s.strip()]
    candidates = env_candidates if env_candidates else DEFAULT_MODEL_CANDIDATES
    seen = set()
    normalized: List[str] = []
    for candidate in candidates:
        if not candidate:
            continue
        model_id = candidate if candidate.startswith("models/") else f"models/{candidate}"
        if model_id in seen:
            continue
        seen.add(model_id)
        normalized.append(model_id)
    return normalized or ["models/gemini-pro-latest"]


def _generate_with_fallback(prompt: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    candidates = _build_model_candidates()
    last_err: Optional[Exception] = None

    for model_id in candidates:
        attempt = 0
        backoff = 0.5
        while attempt < 3:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/{model_id}:generateContent"
                body = {
                    "contents": [{"parts": [{"text": prompt}]}]
                }
                with httpx.Client(timeout=30.0) as client:
                    response = client.post(url, params={"key": api_key}, json=body)
                    response.raise_for_status()
                    data = response.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as exc:  # pragma: no cover - network dependent
                last_err = exc
                status = None
                msg = str(exc).lower()
                if hasattr(exc, "response") and exc.response is not None:
                    status = exc.response.status_code
                elif hasattr(exc, "status_code"):
                    status = getattr(exc, "status_code")

                is_model_not_found = status == 404 or ("not found" in msg and "model" in msg)
                if is_model_not_found:
                    break

                if status == 429 or (status and 400 <= status < 500 and status != 429):
                    if status == 429:
                        break
                    raise

                if status and status >= 500 and attempt < 2:
                    time_to_sleep = backoff
                    backoff *= 2
                    attempt += 1
                    time.sleep(time_to_sleep)
                    continue
                break

    raise last_err or RuntimeError("AI generation failed with all candidate models.")


def _resolve_python_executable() -> str:
    override = os.getenv("PYTHON_PATH") or os.getenv("SCRIPT_RUNNER_PYTHON")
    if override:
        return override
    repo_root = Path(__file__).resolve().parents[2]
    venv_dot = repo_root / ".venv" / "Scripts" / "python.exe"
    if venv_dot.exists():
        return str(venv_dot)
    venv_python = repo_root / "venv" / "Scripts" / "python.exe"
    if venv_python.exists():
        return str(venv_python)
    return sys.executable or "python"


def _reject_unsafe_code(code: str) -> Optional[str]:
    """Return a rejection reason if code tries to load external/synthetic data."""
    lowered = code.lower()
    blocked_snippets = [
        "read_csv(", "read_excel(", "to_csv(", "to_excel(",
        "requests.", "urllib", "http://", "https://", "open(",
        "np.random", "numpy.random", "random.", "faker",
        "seaborn.load_dataset", "sklearn.datasets",
    ]
    for snippet in blocked_snippets:
        if snippet in lowered:
            return f"Script contains blocked pattern: {snippet}"
    return None



