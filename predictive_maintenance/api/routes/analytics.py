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
import math
from datetime import datetime
from predictive_maintenance.core.legacy import *
from predictive_maintenance.core.legacy import (
    _format_history_for_prompt,
    _generate_with_fallback,
    _get_session_dir,
    _query_highsize_page,
    _read_session_meta,
    _sync_parquet_from_csv,
    _write_session_meta,
)
from predictive_maintenance.analysis_engine.analysis_planner import deterministic_plan as analyzer_deterministic_plan
import numpy as np
from typing import Tuple


router = APIRouter(tags=['Analytics'])


def _sanitize_json_value(value: Any):
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, np.floating):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None
    if isinstance(value, dict):
        return {key: _sanitize_json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize_json_value(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_json_value(item) for item in value]
    if isinstance(value, np.ndarray):
        return [_sanitize_json_value(item) for item in value.tolist()]
    if isinstance(value, np.integer):
        return int(value)
    return value


def _make_runtime_dir(prefix: str) -> Path:
    base_dir = Path("predictive_maintenance") / "runtime_uploads"
    base_dir.mkdir(parents=True, exist_ok=True)
    run_dir = base_dir / f"{prefix}{uuid.uuid4().hex}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def _build_deterministic_explanation(profile, plan: Dict[str, Any], results) -> Dict[str, Any]:
    signals_used = list((profile.signals or {}).keys())
    tests_used = [str(item.get("test")) for item in (plan.get("recommended_tests") or []) if item.get("test")]
    statistic_signals = list((results.statistics or {}).keys())
    highlighted = statistic_signals[:3] if statistic_signals else signals_used[:3]
    return {
        "summary": "Deterministic engineering explanation generated because the LLM explanation service was unavailable.",
        "conclusions": [
            f"Computed statistics are available for: {', '.join(highlighted) or 'no detected signals'}.",
            "Use the results table and plots as the primary source of truth for this run.",
        ],
        "limitations": [
            "Narrative explanation fell back to a deterministic template.",
            "Interpretation depth is limited when the external LLM is unavailable.",
        ],
        "tests_used": tests_used,
        "signals_used": signals_used,
    }


@router.get("/api/session/{session_id}/data")
async def get_session_data(
    session_id: str,
    offset: int = 0,
    limit: int = 100,
):
    """Return paged rows for an uploaded analytics session."""
    session_dir = _get_session_dir(session_id)
    csv_path = session_dir / "data.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Session data not found.")
    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(2000, int(limit)))

    try:
        df = pd.read_csv(csv_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read session data: {exc}")
    total_rows = int(df.shape[0])
    meta = _read_session_meta(session_id)
    marked_rows = set(int(r) for r in (meta.get("marked_rows") or []))
    helper_cols = {"__marked__", "__row_index__"}
    for helper in helper_cols:
        if helper in df.columns:
            df = df.drop(columns=[helper])
    columns = [str(c) for c in df.columns]
    page_df = df.iloc[safe_offset : safe_offset + safe_limit].copy()
    page_df.insert(0, "__row_index__", range(safe_offset, safe_offset + len(page_df)))
    page_df.insert(1, "__marked__", [idx in marked_rows for idx in range(safe_offset, safe_offset + len(page_df))])
    page = page_df.fillna("").to_dict(orient="records")
    return {
        "sessionId": session_id,
        "offset": safe_offset,
        "limit": safe_limit,
        "totalRows": total_rows,
        "columns": columns,
        "rows": page,
        "markedRows": sorted(marked_rows),
    }



@router.get("/api/highsize/session/{session_id}/data")
async def get_highsize_session_data(
    session_id: str,
    offset: int = 0,
    limit: int = 250,
    stride: int = 1,
):
    """Fast paging endpoint using DuckDB+Parquet when available."""
    return _query_highsize_page(session_id=session_id, offset=offset, limit=limit, stride=stride)



@router.post("/api/analyze")
async def analyze_dataset(payload: AnalyzeRequest):
    """Run Gemini analysis on the cached dataset."""
    session_dir = _get_session_dir(payload.sessionId)
    csv_path = session_dir / "data.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Data for this session not found. Please upload again.")

    with csv_path.open("r", encoding="utf-8", errors="ignore") as handle:
        lines = []
        for _ in range(6):
            line = handle.readline()
            if not line:
                break
            lines.append(line.rstrip("\n"))
    if not lines:
        raise HTTPException(status_code=400, detail="Stored data is empty.")

    columns = [c.strip() for c in lines[0].split(",") if c.strip()]
    sample_data = "\n".join(lines[:6])

    question = payload.question or ""
    lower_question = question.lower()
    is_viz_request = any(token in lower_question for token in ["chart", "plot", "visualize", "graph", "visualization"])

    history_text = _format_history_for_prompt(payload.history)
    history_context = f"\nPrevious conversation:\n{history_text}\n\n" if history_text else ""

    if payload.requestType == "initial":
        prompt = (
            f"{history_context}You are an expert data analyst. A pandas DataFrame named 'df' is in memory.\n\n"
            "The dataframe may include '__marked__' boolean column indicating user-marked rows.\n\n"
            f"DATASET INFO:\n- Columns: {', '.join(columns)}\n- Sample:\n{sample_data}\n\n"
            f"USER REQUEST: \"{question}\"\n\n"
            "YOUR TASK:\n"
            "Provide a comprehensive, professional analysis of the dataset in Markdown format. Your report must include:\n"
            "1. A summary of data quality, identifying any missing values or potential issues.\n"
            "2. A table of descriptive statistics for each numerical column.\n"
            "3. A detailed interpretation of the statistics and what they imply.\n"
            "4. After the text analysis, provide a SINGLE, COMPLETE Python script in a python block to generate a correlation matrix heatmap.\n"
            "- The script must use the 'df' DataFrame.\n"
            "- Do not use plt.show().\n"
            "- Do not include any other visualizations in this script.\n"
            "- Do NOT use df.to_markdown() or to_markdown.\n"
            "- Save the plot with plt.savefig('plot.png').\n"
            "- Do NOT invent values or fabricate statistics; use df only. If uncertain, say insufficient data.\n"
        )
    elif is_viz_request:
        prompt = (
            f"{history_context}You are a Python data visualization bot. Your SOLE purpose is to generate a Python script to plot user data.\n"
            "A pandas DataFrame named 'df' is already in memory.\n\n"
            "If '__marked__' exists in df, overlay marked rows with a distinct highlight color/style.\n\n"
            f"DATASET COLUMNS: {', '.join(columns)}\n"
            f"USER REQUEST: \"{question}\"\n\n"
            "ABSOLUTE RULES:\n"
            "1. Your ENTIRE response MUST be ONLY a Python script wrapped in a single fenced code block that starts with \"```python\" and ends with \"```\".\n"
            "2. DO NOT write ANY text, explanation, or narrative outside that single fenced block.\n"
            "3. The script MUST generate ONE plot.\n"
            "4. Use the 'df' DataFrame. DO NOT load data.\n"
            "5. Do NOT use plt.show().\n"
            "6. Do NOT print tables or use .to_markdown().\n"
            "7. If you break these rules, the system will fail.\n"
            "8. Do NOT create synthetic/random data; use df only.\n"
            "9. Save the plot with plt.savefig('plot.png').\n"
        )
    else:
        prompt = (
            f"{history_context}You are an expert data analyst. A pandas DataFrame named 'df' is in memory with columns: {', '.join(columns)}.\n"
            "If '__marked__' column exists, treat those rows as user-highlighted priority rows in findings.\n"
            f"The user's request is: \"{question}\"\n\n"
            "Please provide a concise, data-driven answer in Markdown format.\n"
            "- Use the 'df' DataFrame for any calculations. Do not load the data yourself.\n"
            "- If you provide tables, use Markdown.\n"
            "- Do NOT invent values or fabricate statistics; use df only. If uncertain, say insufficient data.\n"
        )

    try:
        response_text = _generate_with_fallback(prompt)
        return {"answer": response_text}
    except Exception as exc:
        status = None
        if hasattr(exc, "response") and exc.response is not None:
            status = exc.response.status_code
        msg = str(exc)
        if status in (429, 503):
            return JSONResponse(status_code=status, content={"error": msg, "retryable": True})
        raise HTTPException(status_code=500, detail=msg)



@router.post("/api/grounded-insight")
async def grounded_insight(payload: GroundedInsightRequest):
    """
    Deterministic, non-hallucinating insight endpoint for slide copilot.
    Returns only values computed from the uploaded session dataset.
    """
    session_dir = _get_session_dir(payload.sessionId)
    csv_path = session_dir / "data.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Data for this session not found. Please upload again.")

    try:
        df = pd.read_csv(csv_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read session data: {exc}")
    if df.empty:
        raise HTTPException(status_code=400, detail="Stored data is empty.")

    meta = _read_session_meta(payload.sessionId)
    marked_rows = sorted({int(r) for r in (meta.get("marked_rows") or []) if int(r) < len(df)})

    q = (payload.question or "").strip().lower()
    n_rows = int(df.shape[0])
    n_cols = int(df.shape[1])
    cols = [str(c) for c in df.columns]
    numeric_cols = [c for c in cols if pd.api.types.is_numeric_dtype(df[c])]

    lines: List[str] = []
    lines.append("Deterministic Slide Copilot (grounded on uploaded data only)")
    lines.append(f"Rows: {n_rows}, Columns: {n_cols}")
    lines.append(f"Columns: {', '.join(cols)}")
    lines.append(f"Marked rows: {len(marked_rows)}")
    if marked_rows:
        marked_preview = df.iloc[marked_rows[:20]].copy()
        marked_preview.insert(0, "__row_index__", marked_rows[:20])
        lines.append("Marked rows preview:")
        lines.append(marked_preview.fillna("").to_markdown(index=False))

    null_counts = {c: int(df[c].isna().sum()) for c in cols}
    missing_cols = [f"{c}={v}" for c, v in null_counts.items() if v > 0]
    if missing_cols:
        lines.append(f"Missing values: {', '.join(missing_cols)}")
    else:
        lines.append("Missing values: none")

    if "show data" in q or "loaded data" in q or "table" in q or "preview" in q:
        preview_rows = min(20, n_rows)
        lines.append(f"Preview ({preview_rows} rows):")
        lines.append(df.head(preview_rows).fillna("").to_markdown(index=False))

    if numeric_cols:
        desc = df[numeric_cols].describe().T
        lines.append("Numeric summary (mean/std/min/max):")
        for c in numeric_cols:
            row = desc.loc[c]
            lines.append(
                f"- {c}: mean={float(row['mean']):.4g}, std={float(row['std']) if not pd.isna(row['std']) else 0:.4g}, "
                f"min={float(row['min']):.4g}, max={float(row['max']):.4g}"
            )

        if ("correlation" in q or "relationship" in q or "impact" in q or "driver" in q) and len(numeric_cols) >= 2:
            corr = df[numeric_cols].corr().replace([np.inf, -np.inf], np.nan)
            pairs: List[Tuple[str, float]] = []
            for i in range(len(numeric_cols)):
                for j in range(i + 1, len(numeric_cols)):
                    c1 = numeric_cols[i]
                    c2 = numeric_cols[j]
                    v = corr.loc[c1, c2]
                    if pd.isna(v):
                        continue
                    pairs.append((f"{c1} vs {c2}", float(v)))
            pairs.sort(key=lambda x: abs(x[1]), reverse=True)
            lines.append("Top correlations:")
            for name, val in pairs[:5]:
                lines.append(f"- {name}: r={val:.4f}")

        if ("anomaly" in q or "outlier" in q) and len(numeric_cols) >= 1:
            anomalies: List[str] = []
            for c in numeric_cols[:8]:
                s = pd.to_numeric(df[c], errors="coerce")
                mu = float(s.mean())
                sd = float(s.std()) if float(s.std()) > 1e-12 else 0.0
                if sd <= 0:
                    continue
                z = ((s - mu) / sd).abs()
                count = int((z > 3.0).sum())
                if count > 0:
                    anomalies.append(f"{c}: {count} rows with |z|>3")
            if anomalies:
                lines.append("Outlier signals:")
                lines.extend([f"- {a}" for a in anomalies])
            else:
                lines.append("Outlier signals: none detected with |z|>3.")
    else:
        lines.append("No numeric columns available for statistical analysis.")

    lines.append("Rule: This response is computed only from the uploaded dataset; no fabricated values.")
    return {"answer": "\n".join(lines)}



@router.post("/api/session/{session_id}/marks")
async def set_session_marks(session_id: str, payload: SessionMarkRequest):
    session_dir = _get_session_dir(session_id)
    csv_path = session_dir / "data.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Session data not found.")
    df = pd.read_csv(csv_path)
    valid = sorted({int(r) for r in payload.marked_rows if int(r) >= 0 and int(r) < len(df)})
    _write_session_meta(session_id, {"marked_rows": valid})
    return {"sessionId": session_id, "markedRows": valid, "count": len(valid)}



@router.post("/api/session/{session_id}/edits")
async def apply_session_edits(session_id: str, payload: SessionEditRequest):
    session_dir = _get_session_dir(session_id)
    csv_path = session_dir / "data.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Session data not found.")
    try:
        df = pd.read_csv(csv_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed reading session CSV: {exc}")

    applied = 0
    for edit in payload.edits:
        row_idx = int(edit.get("row_index", -1))
        column = str(edit.get("column", ""))
        value = edit.get("value", "")
        if row_idx < 0 or row_idx >= len(df) or column not in df.columns:
            continue
        original_dtype = df[column].dtype
        if pd.api.types.is_numeric_dtype(original_dtype):
            try:
                casted = float(value) if str(value).strip() != "" else np.nan
            except Exception:
                casted = np.nan
            df.at[row_idx, column] = casted
        else:
            df.at[row_idx, column] = value
        applied += 1
    df.to_csv(csv_path, index=False)
    _sync_parquet_from_csv(session_id)
    return {"sessionId": session_id, "applied": applied}



@router.post("/api/session/{session_id}/formula")
async def apply_session_formula(session_id: str, payload: SessionFormulaRequest):
    session_dir = _get_session_dir(session_id)
    csv_path = session_dir / "data.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Session data not found.")
    try:
        df = pd.read_csv(csv_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed reading session CSV: {exc}")
    if df.empty:
        raise HTTPException(status_code=400, detail="Dataset is empty.")

    raw_formula = str(payload.formula or "").strip()
    if not raw_formula:
        raise HTTPException(status_code=400, detail="Formula is required.")
    expr = raw_formula[1:] if raw_formula.startswith("=") else raw_formula

    target_col = str(payload.target_column or "").strip() or None
    new_col = str(payload.new_column_name or "").strip() or None
    if not target_col and not new_col:
        raise HTTPException(status_code=400, detail="Provide target_column or new_column_name.")

    dest_col = new_col or target_col
    if not dest_col:
        raise HTTPException(status_code=400, detail="Destination column could not be resolved.")

    safe_locals: Dict[str, Any] = {"np": np, "pd": pd, "df": df}
    for col in df.columns:
        safe_locals[str(col)] = df[col]

    try:
        result = eval(expr, {"__builtins__": {}}, safe_locals)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Formula evaluation failed: {exc}")

    try:
        if isinstance(result, (pd.Series, np.ndarray, list, tuple)):
            if len(result) != len(df):
                raise HTTPException(status_code=400, detail="Formula result length does not match row count.")
            df[dest_col] = result
        else:
            df[dest_col] = [result] * len(df)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed applying formula result: {exc}")

    df.to_csv(csv_path, index=False)
    _sync_parquet_from_csv(session_id)
    return {
        "sessionId": session_id,
        "column": dest_col,
        "rows": int(len(df)),
        "columns": [str(c) for c in df.columns],
    }



@router.post("/analysis/plan", response_model=AnalyzerPlanResponse)
async def analyzer_plan_endpoint(
    dataset_file: UploadFile = File(..., description="CSV or Excel dataset"),
    column_mapping: Optional[str] = Form(None),
    default_date: Optional[str] = Form(None),
    start_date: Optional[str] = Form(None),
):
    try:
        temp_dir = _make_runtime_dir("analysis-plan-")
        try:
            dataset_path = os.path.join(temp_dir, dataset_file.filename or "dataset.csv")
            with open(dataset_path, "wb") as handle:
                handle.write(await dataset_file.read())

            mapping_payload = json.loads(column_mapping) if column_mapping else None
            parsed_default_date = datetime.fromisoformat(default_date).date() if default_date else None
            parsed_start_date = datetime.fromisoformat(start_date).date() if start_date else None

            profile = profile_dataset(
                dataset_path,
                default_date=parsed_default_date,
                start_date=parsed_start_date,
                column_mapping=mapping_payload,
            )

            plan = analyzer_plan(profile.model_dump())
            return AnalyzerPlanResponse(profile=profile, plan=plan)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON for column_mapping.")
    except RuntimeError as exc:
        message = str(exc)
        lowered = message.lower()
        if "statsmodels is required" in lowered:
            raise HTTPException(
                status_code=400,
                detail="statsmodels is required for stationarity tests. Run: pip install statsmodels==0.14.1"
            )
        if "scipy is required" in lowered:
            raise HTTPException(
                status_code=400,
                detail="SciPy is required for distribution tests. Run: pip install scipy==1.12.0"
            )
        if "rate limit" in lowered or "429" in lowered:
            if "profile" in locals():
                plan = analyzer_deterministic_plan(profile.model_dump())
                return AnalyzerPlanResponse(profile=profile, plan=plan)
            raise HTTPException(status_code=503, detail="Gemini rate limit hit. Retry after 30-60 seconds.")
        if "planner output" in lowered or "json schema" in lowered:
            try:
                recovery = analyzer_recover(
                    message,
                    {"stage": "plan", "profile": profile.model_dump() if 'profile' in locals() else {}},
                )
            except Exception:
                recovery = {"suggestions": ["Retry planning with a simplified request."], "notes": [message]}
            raise HTTPException(status_code=502, detail={"error": message, "recovery": recovery})
        raise
    except Exception as exc:
        logger.exception("Analyzer planning failed")
        if "profile" in locals():
            plan = analyzer_deterministic_plan(profile.model_dump())
            return AnalyzerPlanResponse(profile=profile, plan=plan)
        try:
            recovery = analyzer_recover(str(exc), {"stage": "plan"})
        except Exception:
            recovery = {"suggestions": ["Retry planning after resolving the underlying error."], "notes": [str(exc)]}
        raise HTTPException(status_code=500, detail={"error": str(exc), "recovery": recovery})



@router.post("/analysis/run", response_model=AnalyzerRunResponse)
async def analyzer_run_endpoint(
    dataset_file: UploadFile = File(..., description="CSV or Excel dataset"),
    plan_json: str = Form(...),
    column_mapping: Optional[str] = Form(None),
    default_date: Optional[str] = Form(None),
    start_date: Optional[str] = Form(None),
):
    try:
        temp_dir = _make_runtime_dir("analysis-run-")
        try:
            dataset_path = os.path.join(temp_dir, dataset_file.filename or "dataset.csv")
            with open(dataset_path, "wb") as handle:
                handle.write(await dataset_file.read())

            mapping_payload = json.loads(column_mapping) if column_mapping else None
            parsed_default_date = datetime.fromisoformat(default_date).date() if default_date else None
            parsed_start_date = datetime.fromisoformat(start_date).date() if start_date else None

            profile = profile_dataset(
                dataset_path,
                default_date=parsed_default_date,
                start_date=parsed_start_date,
                column_mapping=mapping_payload,
            )
            plan = json.loads(plan_json)

            df = load_dataset(dataset_path, column_mapping=mapping_payload)
            results = analyzer_execute(df, plan)
            validation = analyzer_validate(df, plan, results.statistics)

            max_rows = max((signal.rows for signal in profile.signals.values()), default=0)
            sample_adequacy = min(1.0, max_rows / 500.0)
            noise_scores = []
            p_values = []
            for stat in results.statistics.values():
                if stat.mean and stat.mean != 0 and stat.std is not None:
                    noise_scores.append(max(0.0, 1.0 - abs(stat.std / stat.mean)))
                for value in (stat.p_values or {}).values():
                    if value is not None:
                        p_values.append(value)
            noise_robustness = float(sum(noise_scores) / len(noise_scores)) if noise_scores else 0.5
            statistical_strength = float(sum(1.0 - min(p, 1.0) for p in p_values) / len(p_values)) if p_values else 0.0
            components = {
                "data_completeness": profile.quality_score,
                "sample_adequacy": sample_adequacy,
                "noise_robustness": noise_robustness,
                "statistical_strength": statistical_strength,
                "assumption_risk": 0.2,
            }
            confidence = analyzer_confidence(components, assumption_risk=0.2, penalty=validation["confidence_penalty"])

            report_id = str(uuid.uuid4())

            sample_rows = df.head(500).to_dict(orient="records")
            analyzer_copilot_service.cache_data_sample(report_id, sample_rows)

            explanation_payload = {
                "profile": profile.model_dump(),
                "plan": plan,
                "results": results.model_dump(),
                "validation": validation,
                "confidence": confidence,
            }
            try:
                explanation = analyzer_explain(explanation_payload)
            except Exception:
                explanation = _build_deterministic_explanation(profile, plan, results)

            report = analyzer_build_report(
                report_id=report_id,
                profile=profile,
                plan=plan,
                results=results,
                validation=validation,
                confidence=confidence,
                explanation=explanation,
                assumptions=plan.get("assumptions", []),
                warnings=validation.get("warnings", []),
                errors=[],
            )
            analyzer_report_store.save(report)
            return AnalyzerRunResponse(
                success=True,
                report_id=report.report_id,
                message="Analysis completed.",
                errors=[],
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON for plan or column_mapping.")
    except RuntimeError as exc:
        message = str(exc)
        lowered = message.lower()
        if "explanation output" in lowered or "json schema" in lowered:
            try:
                recovery = analyzer_recover(message, {"stage": "explain"})
            except Exception:
                recovery = {"suggestions": ["Retry explanation generation with the current report data."], "notes": [message]}
            raise HTTPException(status_code=502, detail={"error": message, "recovery": recovery})
        raise
    except Exception as exc:
        logger.exception("Analyzer execution failed")
        try:
            recovery = analyzer_recover(str(exc), {"stage": "run"})
        except Exception:
            recovery = {"suggestions": ["Retry the analyzer run after resolving the underlying error."], "notes": [str(exc)]}
        raise HTTPException(status_code=500, detail={"error": str(exc), "recovery": recovery})



@router.post("/analysis/plan/revise")
async def analyzer_plan_revise_endpoint(payload: AnalyzerPlanReviseRequest):
    try:
        revised = analyzer_revise_plan(
            profile=payload.profile,
            current_plan=payload.current_plan,
            instruction=payload.instruction,
            history=payload.history,
        )
        return {"plan": revised.model_dump(mode="json")}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Plan revision failed: {exc}")



@router.get("/analysis/report/{report_id}")
async def analyzer_report_endpoint(report_id: str):
    report = analyzer_report_store.get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Analysis report not found")
    if hasattr(report, "model_dump"):
        return _sanitize_json_value(report.model_dump(mode="json"))
    return _sanitize_json_value(report)


