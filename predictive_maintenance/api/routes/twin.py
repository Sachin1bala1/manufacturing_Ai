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


router = APIRouter(tags=['Twin'])


@router.post("/industrial/twin/simulate")
async def industrial_twin_simulate(payload: TwinSimulationRequest):
    if not payload.nodes:
        raise HTTPException(status_code=400, detail="At least one node is required.")
    baseline = _simulate_twin_once(payload.nodes, payload.edges, None)
    scenario_results = []
    for scenario in payload.scenarios:
        result = _simulate_twin_once(payload.nodes, payload.edges, scenario)
        deltas = {}
        for node_id, value in result["outputs"].items():
            base = float(baseline["outputs"].get(node_id, 0.0))
            deltas[node_id] = round(float(value - base), 6)
        scenario_results.append({
            "name": scenario.name,
            "outputs": result["outputs"],
            "sink_outputs": result["sink_outputs"],
            "delta_vs_baseline": deltas,
        })
    return _sanitize_jsonable({
        "baseline": baseline,
        "scenarios": scenario_results,
        "nodes": [n.model_dump() for n in payload.nodes],
        "edges": [e.model_dump() for e in payload.edges],
    })


