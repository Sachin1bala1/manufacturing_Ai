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


router = APIRouter(tags=['Industrial'])


@router.get("/industrial/live/streams")
async def industrial_live_streams():
    streams = []
    for entry in industrial_stream_store.values():
        streams.append({
            "stream_id": entry["stream_id"],
            "stream_name": entry["stream_name"],
            "rows": entry["rows"],
            "target_col": entry.get("target_col"),
            "uploaded_at": entry.get("uploaded_at"),
        })
    return {"streams": streams}



@router.get("/industrial/live/drift/{stream_id}")
async def industrial_live_drift(stream_id: str, window: int = 50, baseline: int = 200):
    entry = industrial_stream_store.get(stream_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Stream not found.")
    df = entry["df"]
    return _sanitize_jsonable({
        "stream_id": stream_id,
        "drift": _compute_drift(df, window_size=max(10, int(window)), baseline_size=max(20, int(baseline))),
    })



@router.get("/industrial/live/drivers/{stream_id}")
async def industrial_live_drivers(stream_id: str, target_col: Optional[str] = None):
    entry = industrial_stream_store.get(stream_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Stream not found.")
    df = entry["df"]
    target = target_col or entry.get("target_col")
    if not target:
        raise HTTPException(status_code=400, detail="target_col is required.")
    try:
        drivers = _compute_driver_scores(df, target, top_k=10)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _sanitize_jsonable({
        "stream_id": stream_id,
        "target_col": target,
        "drivers": drivers,
    })



@router.post("/industrial/prescriptive/recommend")
async def industrial_prescriptive_recommend(payload: PrescriptiveRecommendationRequest):
    entry = industrial_stream_store.get(payload.stream_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Stream not found.")
    df = entry["df"].copy()
    if payload.target_col not in df.columns:
        raise HTTPException(status_code=400, detail=f"Target column '{payload.target_col}' not found.")
    numeric = _numeric_cols(df)
    if payload.target_col not in numeric:
        df[payload.target_col] = pd.to_numeric(df[payload.target_col], errors="coerce")
        numeric = _numeric_cols(df)
    features = [c for c in numeric if c != payload.target_col]
    if payload.controllable_vars:
        features = [c for c in features if c in payload.controllable_vars]
    if not features:
        raise HTTPException(status_code=400, detail="No controllable numeric variables available.")

    work = df[features + [payload.target_col]].replace([np.inf, -np.inf], np.nan).dropna()
    if len(work) < 12:
        raise HTTPException(status_code=400, detail="Not enough rows for prescriptive recommendation.")
    X = work[features].to_numpy(dtype=float)
    y = work[payload.target_col].to_numpy(dtype=float)
    X_design = np.column_stack([np.ones(len(X)), X])
    coef = np.linalg.lstsq(X_design, y, rcond=None)[0]

    objective = (payload.objective or "maximize").lower()
    recommendations = []
    total_delta = 0.0
    for idx, var in enumerate(features, start=1):
        beta = float(coef[idx])
        c = payload.constraints.get(var, {}) if isinstance(payload.constraints, dict) else {}
        current = float(c.get("current", work[var].median()))
        var_min = c.get("min", float(work[var].quantile(0.05)))
        var_max = c.get("max", float(work[var].quantile(0.95)))
        max_step = c.get("max_step", max(1e-6, (var_max - var_min) * 0.1))
        direction = 1.0 if (objective == "maximize" and beta >= 0) or (objective == "minimize" and beta < 0) else -1.0
        proposed = current + direction * max_step
        proposed = min(max(proposed, var_min), var_max)
        applied_step = proposed - current
        predicted_delta = beta * applied_step
        total_delta += predicted_delta
        recommendations.append({
            "variable": var,
            "coefficient": round(beta, 6),
            "current": round(current, 6),
            "proposed": round(proposed, 6),
            "applied_step": round(applied_step, 6),
            "guardrails": {"min": var_min, "max": var_max, "max_step": max_step},
            "expected_target_delta": round(predicted_delta, 6),
            "action": f"{'Increase' if applied_step >= 0 else 'Decrease'} {var} by {abs(applied_step):.4g}",
        })
    recommendations.sort(key=lambda x: abs(x["expected_target_delta"]), reverse=True)
    confidence = min(0.95, float(np.sqrt(len(work) / 200.0)))
    return _sanitize_jsonable({
        "stream_id": payload.stream_id,
        "target_col": payload.target_col,
        "objective": objective,
        "recommendations": recommendations[:8],
        "predicted_total_target_delta": round(float(total_delta), 6),
        "confidence": round(confidence, 4),
        "model": {
            "intercept": float(coef[0]),
            "n_rows": int(len(work)),
            "features": features,
        },
        "guardrail_note": "All recommended setpoint moves are clipped by min/max and max_step constraints.",
    })


