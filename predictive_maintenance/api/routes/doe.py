from fastapi import APIRouter, UploadFile, File, Form, HTTPException, BackgroundTasks, Body
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse, FileResponse
from typing import List, Dict, Any, Optional
import json
import tempfile
from pathlib import Path
import pandas as pd
import sys
import os
import shutil
import uuid
from datetime import datetime
from predictive_maintenance.core.legacy import *
from predictive_maintenance.core.legacy import (
    _DOE_TUTOR_CACHE,
    _DOE_TUTOR_CACHE_TTL_SEC,
    _DOE_TUTOR_COPILOT,
    _DOE_TUTOR_LAST_429,
    _build_doe_plot_explanations,
    _build_doe_summary,
    _build_enterprise_context,
    _clean_dataframe_for_analysis,
    _deterministic_doe_recommend,
    _doe_tutor_cache_key,
    _doe_tutor_fallback,
    _enterprise_llm_json,
    _extract_doe_tutor_answer,
    _fallback_doe_orchestrator,
    _generate_with_fallback,
    _looks_truncated_answer,
    _sanitize_jsonable,
    _validate_enterprise_context,
)


router = APIRouter(tags=['Doe'])


@router.post("/enterprise/doe-orchestrator/run")
async def run_enterprise_doe_orchestrator(payload: DoeOrchestratorRequest):
    _validate_enterprise_context(payload)
    context = _build_enterprise_context(payload)
    fallback = _fallback_doe_orchestrator(
        context=context,
        max_additional_runs=payload.max_additional_runs,
        confidence_target=payload.confidence_target,
        safety_constraints=payload.safety_constraints,
    )

    prompt = (
        "You are an autonomous DOE orchestrator for manufacturing optimization. "
        "Propose a production-safe sequential experiment plan. "
        "Return JSON only with keys: summary, go_no_go, recommended_next_runs, stop_criteria, safety_checks, python_script. "
        "recommended_next_runs should contain run_order, settings, expected_learning, risk_level. "
        "python_script is optional and must run standalone to plot DOE progression if provided. "
        f"MAX_ADDITIONAL_RUNS: {payload.max_additional_runs}\n"
        f"CONFIDENCE_TARGET: {payload.confidence_target}\n"
        f"SAFETY_CONSTRAINTS: {json.dumps(payload.safety_constraints)}\n"
        f"OBJECTIVE: {payload.objective or ''}\n"
        f"NOTES: {payload.notes or ''}\n"
        f"CONTEXT: {json.dumps(context, default=str)}"
    )

    parsed = _enterprise_llm_json(prompt)
    if not parsed:
        return fallback

    return {
        "summary": parsed.get("summary") or fallback["summary"],
        "go_no_go": parsed.get("go_no_go") or fallback["go_no_go"],
        "recommended_next_runs": parsed.get("recommended_next_runs") or fallback["recommended_next_runs"],
        "stop_criteria": parsed.get("stop_criteria") or fallback["stop_criteria"],
        "safety_checks": parsed.get("safety_checks") or fallback["safety_checks"],
        "python_script": parsed.get("python_script"),
        "llm_used": True,
    }



@router.get("/doe/report/{report_id}")
async def get_doe_report(report_id: str):
    report = doe_report_store.get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="DOE report not found")
    return report



@router.get("/doe/agent/logs/{report_id}")
async def get_doe_agent_logs(report_id: str):
    logs = doe_agent_log_store.get(report_id)
    if not logs:
        raise HTTPException(status_code=404, detail="DOE report logs not found")
    return {"report_id": report_id, "logs": logs}



@router.post("/doe/wizard/recommend")
async def doe_wizard_recommend(payload: DOEWizardRecommendRequest):
    """Run-constrained DOE method recommendation with deterministic core + optional AI wording."""
    request_payload = payload.model_dump()
    base = _deterministic_doe_recommend(request_payload)

    # Keep method selection deterministic; AI can only improve explanation wording.
    try:
        prompt = (
            "You are a senior DOE expert. Do NOT change the selected method.\n"
            "Improve the explanation only.\n"
            "Return JSON with keys: method, reason, plain_english.\n"
            f"SELECTED_METHOD: {base['method']}\n"
            f"BASE_REASON: {base['reason']}\n"
            f"INPUT: {request_payload}\n"
        )
        text = _generate_with_fallback(prompt)
        data = json.loads(text)
        if isinstance(data, dict):
            ai_method = str(data.get("method") or "").strip().lower()
            if ai_method and ai_method != str(base["method"]).strip().lower():
                return base
            merged = dict(base)
            if isinstance(data.get("reason"), str) and data["reason"].strip():
                merged["reason"] = data["reason"].strip()
            if isinstance(data.get("plain_english"), str) and data["plain_english"].strip():
                merged["plain_english"] = data["plain_english"].strip()
            return merged
    except Exception:
        pass

    return base



@router.post("/doe/wizard/design")
async def doe_wizard_design(payload: DOEWizardDesignRequest):
    """Generate DOE experiment matrix."""
    try:
        factors = [
            WizardFactor(
                name=f.name,
                low=f.low,
                high=f.high,
                levels=f.levels,
            )
            for f in payload.factors
        ]
        df, meta = generate_design(
            payload.method,
            factors,
            center_points=payload.center_points or 0,
            replicates=payload.replicates or 1,
        )
        df.insert(0, "run_id", range(1, len(df) + 1))
        return {
            "matrix": df.to_dict(orient="records"),
            "meta": meta,
            "columns": list(df.columns),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("DOE design generation failed")
        raise HTTPException(status_code=500, detail=f"DOE design generation failed: {exc}")



@router.post("/doe/wizard/analyze")
async def doe_wizard_analyze(
    results_file: UploadFile = File(..., description="Results CSV/Excel with factor columns and response"),
    response_column: Optional[str] = Form(None),
    response_name: Optional[str] = Form(None),
    factors_json: str = Form(...),
    include_interactions: bool = Form(True),
):
    """Analyze DOE results with ANOVA, main effects, and optimization."""
    try:
        factors_payload = json.loads(factors_json)
        factors = [WizardFactor(**item) for item in factors_payload]
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid factors_json.")

    suffix = Path(results_file.filename or "").suffix.lower()
    with tempfile.TemporaryDirectory() as temp_dir:
        file_path = Path(temp_dir) / f"results{suffix}"
        file_path.write_bytes(await results_file.read())
        if suffix in {".xls", ".xlsx"}:
            df = pd.read_excel(file_path)
        else:
            df = pd.read_csv(file_path)

    # Resolve response column (case-insensitive), and auto-pick if missing
    resolved_response_name = response_column or response_name or ""
    col_map = {str(col).strip().lower(): col for col in df.columns}
    response_key = str(resolved_response_name or "").strip().lower()
    resolved_response = col_map.get(response_key)
    if not resolved_response:
        # Try common defaults before falling back to a numeric column
        for candidate in ("response", "result", "output", "y"):
            if candidate in col_map:
                resolved_response = col_map[candidate]
                break
    if not resolved_response:
        numeric_cols = df.select_dtypes(include=["number"]).columns.tolist()
        if numeric_cols:
            resolved_response = numeric_cols[-1]
    if not resolved_response:
        resolved_response = resolved_response_name or ""

    # Pre-clean data to avoid NaN/inf model failures (drop any row with NaN/inf)
    clean_result = _clean_dataframe_for_analysis(df)
    df = clean_result["df"]

    try:
        analysis = analyze_results(
            df,
            response_col=resolved_response,
            factors=[
                WizardFactor(name=f.name, low=f.low, high=f.high, levels=f.levels) for f in factors
            ],
            include_interactions=include_interactions,
        )
    except Exception as exc:
        # Fallback: return summary-only analysis to avoid hard failure
        warnings = [f"Analysis fallback: {exc}"]
        if clean_result["dropped_rows"] > 0:
            warnings.insert(
                0,
                f"Cleaned file: dropped {clean_result['dropped_rows']} rows containing NaN/inf values.",
            )
        if not resolved_response or str(resolved_response).strip() == "":
            warnings.append(
                f"Response column not found. Available columns: {list(df.columns)}"
            )
            summary = {
                "rows": int(df.shape[0]),
                "response_mean": None,
                "response_std": None,
            }
        else:
            series = df[resolved_response]
            summary = {
                "rows": int(df.shape[0]),
                "response_mean": float(series.mean()),
                "response_std": float(series.std()),
            }
        analysis = {
            "formula": None,
            "anova": [],
            "main_effects": {},
            "warnings": warnings,
            "model_summary": {},
            "optimization": {"recommended_settings": {}, "predicted_response": None},
            "confidence": 0.0,
            "summary": summary,
        }

    if isinstance(analysis, dict) and clean_result["dropped_rows"] > 0:
        analysis.setdefault("warnings", [])
        analysis["warnings"].insert(
            0,
            f"Cleaned file: dropped {clean_result['dropped_rows']} rows containing NaN/inf values.",
        )

    # AI-style concise engineering summary
    if isinstance(analysis, dict):
        summary_text = _build_doe_summary(analysis)
        analysis["ai_summary"] = summary_text
        analysis["plot_explanations"] = _build_doe_plot_explanations(analysis)
        try:
            api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
            if api_key and not (_DOE_TUTOR_LAST_429 and (time.time() - _DOE_TUTOR_LAST_429) < 30):
                prompt = (
                    "You are an engineering DOE analyst. Provide a concise 4-6 sentence summary "
                    "for an engineer. Highlight model fit, strongest effects, and any caveats. "
                    "Do not invent data.\n"
                    f"ANALYSIS: {json.dumps(analysis, default=str)}"
                )
                ai_text = _generate_with_fallback(prompt)
                if ai_text:
                    analysis["ai_summary"] = ai_text.strip()
                # Plot explanations
                plot_prompt = (
                    "Return JSON with keys: main_effects, anova, correlation, regression, residuals_vs_fitted, qq, leverage. "
                    "Each value must be a 1-2 sentence explanation of what the plot indicates for this analysis. "
                    "Do not invent data, use generic interpretation if specifics are unavailable.\n"
                    f"ANALYSIS: {json.dumps(analysis, default=str)}"
                )
                plot_text = _generate_with_fallback(plot_prompt)
                try:
                    plot_json = json.loads(plot_text)
                    if isinstance(plot_json, dict):
                        analysis["plot_explanations"] = plot_json
                except Exception:
                    pass
        except Exception as exc:
            if "429" in str(exc) or "rate limit" in str(exc).lower():
                _DOE_TUTOR_LAST_429 = time.time()

    return JSONResponse(content=_sanitize_jsonable({
        "analysis": analysis,
        "rows": int(df.shape[0]),
        "response_column": resolved_response or response_column,
    }))



@router.post("/doe/wizard/clean")
async def doe_wizard_clean(
    results_file: UploadFile = File(..., description="Results CSV/Excel to clean"),
):
    """Clean DOE results by dropping rows with NaN/inf and return cleaned CSV."""
    suffix = Path(results_file.filename or "").suffix.lower()
    with tempfile.TemporaryDirectory() as temp_dir:
        file_path = Path(temp_dir) / f"results{suffix}"
        file_path.write_bytes(await results_file.read())
        if suffix in {".xls", ".xlsx"}:
            df = pd.read_excel(file_path)
        else:
            df = pd.read_csv(file_path)

    clean_result = _clean_dataframe_for_analysis(df)
    df_clean = clean_result["df"]

    output_name = f"cleaned_{Path(results_file.filename or 'results.csv').stem}.csv"
    csv_bytes = df_clean.to_csv(index=False).encode("utf-8")
    payload = {
        "filename": output_name,
        "cleaned_rows": clean_result["cleaned_rows"],
        "dropped_rows": clean_result["dropped_rows"],
        "file_base64": base64.b64encode(csv_bytes).decode("utf-8"),
    }
    return payload



@router.post("/doe/wizard/chat")
async def doe_wizard_chat(payload: Dict[str, Any]):
    """AI tutor/chat for DOE questions."""
    question = payload.get("question", "")
    context = payload.get("context", {})
    prompt = (
        "You are a senior DOE expert and engineering statistician. "
        "Answer with practical, actionable guidance and correct statistical reasoning. "
        "Use plain English, but do not oversimplify. "
        "If the user asks about factor impact, explain main effects, interactions, and how to verify with ANOVA or plots. "
        "If you need data to be precise, say what data is required. "
        "Keep responses concise and structured. "
        "Return JSON only: {\"answer\": \"...\"}.\n"
        f"CONTEXT: {json.dumps(context, default=str)}\n"
        f"QUESTION: {question}\n"
    )
    try:
        global _DOE_TUTOR_LAST_429
        cache_key = _doe_tutor_cache_key(question, context)
        cached = _DOE_TUTOR_CACHE.get(cache_key)
        if cached and (time.time() - cached["ts"]) < _DOE_TUTOR_CACHE_TTL_SEC:
            return {"answer": cached["answer"]}

        if _DOE_TUTOR_LAST_429 and (time.time() - _DOE_TUTOR_LAST_429) < 30:
            return {"answer": _doe_tutor_fallback(question, context)}

        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return {"answer": _doe_tutor_fallback(question, context)}

        # Use the same Gemini model resolution as the compare copilot
        _DOE_TUTOR_COPILOT.resolve_model(api_key)

        backoff = 0.5
        last_error: Optional[Exception] = None
        for _ in range(3):
            try:
                raw = _DOE_TUTOR_COPILOT._query_gemini(api_key, prompt)
                data = None
                try:
                    data = json.loads(raw)
                except Exception:
                    data = _DOE_TUTOR_COPILOT._parse_model_response(raw)
                answer = _extract_doe_tutor_answer(raw, data if isinstance(data, dict) else None)

                # If model was cut off, request continuation and stitch once.
                if _looks_truncated_answer(answer):
                    cont_prompt = (
                        "Continue the same answer from exactly where it stopped. "
                        "Do not repeat previous text. Keep it concise and complete.\n"
                        f"PREVIOUS_PARTIAL_ANSWER: {answer}\n"
                    )
                    raw_cont = _DOE_TUTOR_COPILOT._query_gemini(api_key, cont_prompt)
                    data_cont = None
                    try:
                        data_cont = json.loads(raw_cont)
                    except Exception:
                        data_cont = _DOE_TUTOR_COPILOT._parse_model_response(raw_cont)
                    continuation = _extract_doe_tutor_answer(raw_cont, data_cont if isinstance(data_cont, dict) else None)
                    if continuation:
                        answer = f"{answer.rstrip()}\n{continuation.lstrip()}"
                if not answer:
                    answer = _doe_tutor_fallback(question, context)
                _DOE_TUTOR_CACHE[cache_key] = {"ts": time.time(), "answer": answer}
                return {"answer": answer}
            except Exception as exc:
                last_error = exc
                msg = str(exc)
                if "429" in msg or "rate limit" in msg.lower():
                    _DOE_TUTOR_LAST_429 = time.time()
                    time.sleep(backoff)
                    backoff *= 2
                    continue
                time.sleep(backoff)
                backoff *= 2
        raise RuntimeError(last_error) if last_error else RuntimeError("DOE tutor failed.")
    except Exception as exc:
        message = str(exc)
        if "429" in message or "rate limit" in message.lower():
            _DOE_TUTOR_LAST_429 = time.time()
            return {"answer": _doe_tutor_fallback(question, context)}
        raise HTTPException(status_code=502, detail=f"DOE tutor failed: {exc}")


