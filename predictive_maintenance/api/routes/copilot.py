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
    _build_baseline_bands,
    _build_failure_mode_timeline,
    _build_sensor_history,
)


router = APIRouter(tags=['Copilot'])


@router.get("/copilot/status")
async def get_copilot_status():
    """Return copilot LLM availability and configured model."""
    return {
        "llm_enabled": copilot_service.llm_enabled(),
        "model": copilot_service._resolved_model or copilot_service.model
    }



@router.post("/copilot/model-refresh")
async def refresh_copilot_model():
    """Force refresh of the copilot model selection."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY is not configured.")
    model = copilot_service.refresh_model(api_key)
    return {"model": model}



@router.get("/compare/copilot/status")
async def get_compare_copilot_status():
    """Return comparison copilot LLM availability and configured model."""
    return {
        "llm_enabled": compare_copilot_service.llm_enabled(),
        "model": compare_copilot_service._resolved_model or compare_copilot_service.model
    }



@router.post("/compare/copilot/model-refresh")
async def refresh_compare_copilot_model():
    """Force refresh of the comparison copilot model selection."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY is not configured.")
    model = compare_copilot_service.refresh_model(api_key)
    return {"model": model}



@router.post("/compare/copilot/context/{report_id}")
async def get_compare_copilot_context(
    report_id: str,
    payload: Optional[ComparisonCopilotContextRequest] = None
):
    """Return structured context for comparison copilot prompts."""
    report = comparison_report_store.get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    session_id = payload.session_id if payload else None
    if not session_id:
        session_id = f"compare_session_{int(datetime.now().timestamp() * 1000)}"

    context = compare_copilot_service.build_context(report)
    compare_copilot_service.set_session_context(session_id, report_id, context)

    return {
        "session_id": session_id,
        "context": context,
        "generated_at": datetime.now().isoformat()
    }



@router.post("/compare/copilot/query", response_model=CopilotResponse)
async def compare_copilot_query(payload: ComparisonCopilotQueryRequest):
    """Return comparison copilot explanation with guardrails."""
    report = comparison_report_store.get(payload.report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    context = compare_copilot_service.get_session_context(payload.session_id, payload.report_id)
    if context is None:
        context = compare_copilot_service.build_context(report)
        if payload.session_id:
            compare_copilot_service.set_session_context(payload.session_id, payload.report_id, context)

    try:
        return compare_copilot_service.answer_query(
            report_id=payload.report_id,
            role=payload.role,
            question=payload.question,
            context=context,
            session_id=payload.session_id
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))



@router.post("/compare/copilot/session/{session_id}/reset")
async def reset_compare_copilot_session(session_id: str):
    """Reset comparison copilot memory for a session."""
    compare_copilot_service.reset_memory(session_id)
    return {"status": "reset", "session_id": session_id}



@router.get("/analysis/copilot/status")
async def get_analyzer_copilot_status():
    """Return analyzer copilot LLM availability and configured model."""
    return {
        "llm_enabled": analyzer_copilot_service.llm_enabled(),
        "model": analyzer_copilot_service._resolved_model or analyzer_copilot_service.model
    }



@router.post("/analysis/copilot/model-refresh")
async def refresh_analyzer_copilot_model():
    """Force refresh of the analyzer copilot model selection."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY is not configured.")
    model = analyzer_copilot_service.refresh_model(api_key)
    return {"model": model}



@router.post("/analysis/copilot/context/{report_id}", response_model=AnalyzerCopilotContextResponse)
async def get_analyzer_copilot_context(
    report_id: str,
    payload: Optional[AnalyzerCopilotContextRequest] = None,
):
    """Return structured context for analyzer copilot prompts."""
    report = analyzer_report_store.get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Analyzer report not found")

    session_id = payload.session_id if payload else None
    context = analyzer_copilot_service.build_context(report)
    if session_id:
        analyzer_copilot_service.set_session_context(session_id, report_id, context)
    return AnalyzerCopilotContextResponse(
        report_id=report_id,
        generated_at=datetime.utcnow().isoformat()
    )



@router.post("/analysis/copilot/query", response_model=CopilotResponse)
async def analyzer_copilot_query(payload: AnalyzerCopilotQueryRequest):
    """Return analyzer copilot explanation with guardrails."""
    report = analyzer_report_store.get(payload.report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Analyzer report not found")

    context = analyzer_copilot_service.get_session_context(payload.session_id, payload.report_id)
    if not context:
        context = analyzer_copilot_service.build_context(report)
        if payload.session_id:
            analyzer_copilot_service.set_session_context(payload.session_id, payload.report_id, context)

    try:
        return analyzer_copilot_service.answer_query(
            report_id=payload.report_id,
            role=payload.role,
            question=payload.question,
            context=context,
            session_id=payload.session_id,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))



@router.post("/analysis/copilot/session/{session_id}/reset")
async def reset_analyzer_copilot_session(session_id: str):
    """Reset analyzer copilot memory for a session."""
    analyzer_copilot_service.reset_memory(session_id)
    return {"status": "reset", "session_id": session_id}



@router.post("/copilot/context/{asset_id}")
async def get_copilot_context(asset_id: str, payload: Optional[CopilotContextRequest] = None):
    """Return structured context for copilot prompt building."""
    if asset_id not in asset_data_store:
        raise HTTPException(status_code=404, detail=f"Asset {asset_id} not found")

    sensor_data = asset_data_store[asset_id]
    maintenance_history = maintenance_data_store.get(asset_id, [])
    asset_type = determine_asset_type(asset_id)
    failure_mode_assessments = rules_engine.evaluate_asset(
        asset_id, asset_type, sensor_data, maintenance_history
    )
    assessment = risk_scoring_service.compute_risk_assessment(
        asset_id, asset_type, failure_mode_assessments, sensor_data, maintenance_history
    )
    baselines = baseline_service.compute_baselines(sensor_data[-100:])
    asset_baselines = baselines.get(asset_id, [])
    latest_timestamp = max(s.timestamp for s in sensor_data)

    context = copilot_service.build_context(
        asset_id=asset_id,
        asset_type=asset_type.value,
        sensor_history=_build_sensor_history(sensor_data),
        maintenance_history=[m.model_dump() for m in maintenance_history],
        risk_assessment=assessment.model_dump(),
        failure_mode_breakdown=[
            {
                "failure_mode_id": r.failure_mode_id,
                "stage": r.stage.value,
                "risk_score": r.risk_score,
                "confidence": r.confidence_score,
                "skill_level_required": r.skill_level_required.value,
                "recommended_action": r.recommended_action,
                "explanation": r.explanation,
                "indicators": [ind.model_dump() for ind in r.indicators]
            }
            for r in failure_mode_assessments
        ],
        baseline_bands=_build_baseline_bands(asset_baselines),
        failure_mode_timeline=_build_failure_mode_timeline(
            failure_mode_assessments, latest_timestamp
        )
    )

    return {
        "context": context,
        "generated_at": datetime.now().isoformat()
    }



@router.post("/copilot/query", response_model=CopilotResponse)
async def copilot_query(payload: CopilotQueryRequest):
    """Return copilot explanation with guardrails."""
    asset_id = payload.asset_id
    if asset_id not in asset_data_store:
        raise HTTPException(status_code=404, detail=f"Asset {asset_id} not found")

    sensor_data = asset_data_store[asset_id]
    maintenance_history = maintenance_data_store.get(asset_id, [])
    asset_type = determine_asset_type(asset_id)
    failure_mode_assessments = rules_engine.evaluate_asset(
        asset_id, asset_type, sensor_data, maintenance_history
    )
    assessment = risk_scoring_service.compute_risk_assessment(
        asset_id, asset_type, failure_mode_assessments, sensor_data, maintenance_history
    )
    baselines = baseline_service.compute_baselines(sensor_data[-100:])
    asset_baselines = baselines.get(asset_id, [])
    latest_timestamp = max(s.timestamp for s in sensor_data)

    context = copilot_service.build_context(
        asset_id=asset_id,
        asset_type=asset_type.value,
        sensor_history=_build_sensor_history(sensor_data),
        maintenance_history=[m.model_dump() for m in maintenance_history],
        risk_assessment=assessment.model_dump(),
        failure_mode_breakdown=[
            {
                "failure_mode_id": r.failure_mode_id,
                "stage": r.stage.value,
                "risk_score": r.risk_score,
                "confidence": r.confidence_score,
                "skill_level_required": r.skill_level_required.value,
                "recommended_action": r.recommended_action,
                "explanation": r.explanation,
                "indicators": [ind.model_dump() for ind in r.indicators]
            }
            for r in failure_mode_assessments
        ],
        baseline_bands=_build_baseline_bands(asset_baselines),
        failure_mode_timeline=_build_failure_mode_timeline(
            failure_mode_assessments, latest_timestamp
        )
    )

    try:
        return copilot_service.answer_query(
            asset_id=asset_id,
            role=payload.role,
            question=payload.question,
            context=context,
            session_id=payload.session_id
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))



@router.post("/copilot/session/{session_id}/reset")
async def reset_copilot_session(session_id: str):
    """Reset copilot memory for a session."""
    copilot_service.reset_memory(session_id)
    return {"status": "reset", "session_id": session_id}


