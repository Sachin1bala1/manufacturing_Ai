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


router = APIRouter(tags=['Agent'])


@router.post("/agent/time/recommendation", response_model=AgentRecommendation)
async def time_recommendation(payload: TimeRecommendationRequest):
    """Return a deterministic time resolution recommendation for a report."""
    report = ingestion_report_store.get(payload.report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Ingestion report not found")
    recommendation = time_resolution_agent.analyze(report)
    return AgentRecommendation(**recommendation)



@router.post("/agent/time/policy", response_model=ExecutionPolicyDecision)
async def time_policy_decision(payload: TimeRecommendationRequest):
    """Apply execution policy gate to a recommendation."""
    report = ingestion_report_store.get(payload.report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Ingestion report not found")
    recommendation = time_resolution_agent.analyze(report)
    decision = evaluate_execution_policy(recommendation)
    return ExecutionPolicyDecision(auto_apply=decision.auto_apply, reason=decision.reason)



@router.post("/agent/confirm_fix")
async def confirm_fix(payload: OperatorConfirmationRequest):
    """Record operator confirmation of a suggested fix."""
    record = payload.model_dump()
    operator_confirmation_store.append(record)
    return {"status": "recorded", "record": record}



@router.get("/agent/context/{asset_id}")
async def get_agent_context(asset_id: str):
    """Return historical reasoning context for operator-facing assistance."""
    return await get_copilot_context(asset_id)


