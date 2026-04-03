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


router = APIRouter(tags=['Compare'])


@router.get("/compare/report/{report_id}")
async def get_compare_report(report_id: str):
    report = comparison_report_store.get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report



@router.get("/compare/health")
async def compare_health():
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "reports_cached": comparison_report_store.count()
    }



@router.post("/compare/agent/run")
async def run_compare_agent(
    baseline_file: UploadFile = File(...),
    experiment_file: UploadFile = File(...),
    asset_id: Optional[str] = Form(None),
    analysis_mode: Optional[str] = Form("ai_assisted")
):
    """Run comparison pipeline with agent logging."""
    response = await compare_upload(
        baseline_file=baseline_file,
        experiment_file=experiment_file,
        asset_id=asset_id,
        analysis_mode=analysis_mode
    )
    if isinstance(response, JSONResponse):
        payload = response.body.decode("utf-8")
        return JSONResponse(status_code=response.status_code, content=json.loads(payload))
    return response



@router.get("/compare/agent/status/{job_id}")
async def compare_agent_status(job_id: str):
    job = comparison_job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job_id": job_id, "status": job.get("status"), "warnings": job.get("warnings"), "errors": job.get("errors")}



@router.get("/compare/agent/logs/{job_id}")
async def compare_agent_logs(job_id: str):
    job = comparison_job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job_id": job_id, "logs": job.get("agent_logs")}


