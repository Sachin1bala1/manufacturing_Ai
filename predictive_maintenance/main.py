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
import tempfile
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from pathlib import Path
import logging

from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks, Form
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from .models.data_models import (
    UploadResponse, RiskSummaryResponse, APIError,
    AssetType, SensorDataPoint, MaintenanceLog,
    CopilotContextRequest, CopilotQueryRequest, CopilotResponse,
    TimeNormalizationRequest, TimeNormalizationResponse,
    AgentRecommendation, OperatorConfirmationRequest,
    TimeRecommendationRequest, ExecutionPolicyDecision
)
from .ingestion.ingestion import DataIngestionService
from .baseline.baseline import BaselineService
from .rules.rules import RulesEngine
from .risk_scoring.risk_scoring import RiskScoringService
from .reports.reports import ReportsService
from .copilot.copilot import CopilotService
from .agent.time_resolution_agent import TimeResolutionAgent
from .policy.execution_policy import evaluate_execution_policy
from .time_intelligence.time_normalizer import normalize_time

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Initialize FastAPI app
app = FastAPI(
    title="Predictive Maintenance API",
    description="Deterministic predictive maintenance system for industrial assets",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "http://localhost:3002",
        "http://127.0.0.1:3002",
        "http://localhost:3003",
        "http://127.0.0.1:3003",
        "http://localhost:3004",
        "http://127.0.0.1:3004"
    ],  # Frontend URLs (multiple ports)
    allow_credentials=True,
    allow_methods=["*"],  # Allow all HTTP methods
    allow_headers=["*"],  # Allow all headers
)

# Initialize services
ingestion_service = DataIngestionService()
baseline_service = BaselineService()
rules_engine = RulesEngine(baseline_service)
risk_scoring_service = RiskScoringService()
reports_service = ReportsService()
copilot_service = CopilotService()
time_resolution_agent = TimeResolutionAgent()

# In-memory storage for demo (production would use database)
asset_data_store: Dict[str, List[SensorDataPoint]] = {}
maintenance_data_store: Dict[str, List[MaintenanceLog]] = {}
last_assessment_store: Dict[str, Any] = {}
ingestion_report_store: Dict[str, Dict[str, Any]] = {}
operator_confirmation_store: List[Dict[str, Any]] = []


@app.get("/")
async def root():
    """Root endpoint with API information."""
    return {
        "message": "Predictive Maintenance API",
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": {
            "upload": "POST /upload - Upload sensor data and maintenance logs",
            "risk_summary": "GET /risk_summary - Get risk assessment summary"
        }
    }


@app.post("/upload", response_model=UploadResponse)
async def upload_data(
    background_tasks: BackgroundTasks,
    sensor_data: UploadFile = File(..., description="CSV file with sensor readings"),
    maintenance_logs: Optional[UploadFile] = File(None, description="CSV file with maintenance history"),
    asset_id: Optional[str] = Form(None),
    asset_type: Optional[str] = Form(None),
    default_date: Optional[str] = Form(None),
    start_date: Optional[str] = Form(None)
):
    """
    Upload CSV files containing sensor data and maintenance logs.

    **Sensor Data CSV Format:**
    - timestamp: ISO 8601 datetime
    - asset_id: Asset identifier
    - temperature: Temperature in Celsius
    - vibration: Vibration amplitude in mm/s
    - run_hours: Cumulative operating hours

    **Maintenance Logs CSV Format:**
    - asset_id: Asset identifier
    - failure_type: Type of failure/maintenance
    - failure_date: ISO 8601 datetime of failure/maintenance

    Returns processing results and any errors encountered.
    """
    try:
        # Validate file types
        if not sensor_data.filename.endswith('.csv'):
            raise HTTPException(status_code=400, detail="Sensor data must be a CSV file")

        if maintenance_logs and not maintenance_logs.filename.endswith('.csv'):
            raise HTTPException(status_code=400, detail="Maintenance logs must be a CSV file")

        # Save uploaded files temporarily
        with tempfile.TemporaryDirectory() as temp_dir:
            sensor_file_path = os.path.join(temp_dir, "sensor_data.csv")
            maintenance_file_path = os.path.join(temp_dir, "maintenance_logs.csv") if maintenance_logs else None

            # Save sensor data file
            with open(sensor_file_path, "wb") as f:
                content = await sensor_data.read()
                f.write(content)

            # Save maintenance logs file if provided
            if maintenance_logs:
                with open(maintenance_file_path, "wb") as f:
                    content = await maintenance_logs.read()
                    f.write(content)

            # Resolve asset context
            resolved_asset_id = asset_id or "ASSET-UNKNOWN"
            if asset_type:
                try:
                    resolved_asset_type = AssetType(asset_type)
                except ValueError:
                    raise HTTPException(status_code=400, detail="Invalid asset_type provided")
            else:
                resolved_asset_type = determine_asset_type(resolved_asset_id)

            # Parse optional dates
            parsed_default_date = datetime.fromisoformat(default_date).date() if default_date else None
            parsed_start_date = datetime.fromisoformat(start_date).date() if start_date else None

            # Process sensor data (agentic ingestion)
            sensor_points, sensor_errors, sensor_warnings, report = ingestion_service.process_sensor_file(
                sensor_file_path,
                resolved_asset_id,
                resolved_asset_type,
                default_date=parsed_default_date,
                start_date=parsed_start_date
            )

            if asset_id is None:
                report["assumptions"] = report.get("assumptions", []) + ["asset_id not provided; defaulted to ASSET-UNKNOWN"]
            if asset_type is None:
                report["assumptions"] = report.get("assumptions", []) + [f"asset_type inferred as {resolved_asset_type.value}"]

            ingestion_report_store[report["report_id"]] = report

            # Process maintenance logs if provided
            maintenance_records = []
            maintenance_errors = []
            if maintenance_file_path:
                maintenance_records, maintenance_errors = ingestion_service.process_maintenance_csv(
                    maintenance_file_path
                )

            # Store processed data
            all_errors = sensor_errors + maintenance_errors
            all_warnings = sensor_warnings

            if sensor_points:
                # Group sensor data by asset
                for point in sensor_points:
                    if point.asset_id not in asset_data_store:
                        asset_data_store[point.asset_id] = []
                    asset_data_store[point.asset_id].append(point)

                logger.info(f"Stored {len(sensor_points)} sensor readings for {len(set(p.asset_id for p in sensor_points))} assets")

            if maintenance_records:
                # Group maintenance data by asset
                for record in maintenance_records:
                    if record.asset_id not in maintenance_data_store:
                        maintenance_data_store[record.asset_id] = []
                    maintenance_data_store[record.asset_id].append(record)

                logger.info(f"Stored {len(maintenance_records)} maintenance records for {len(set(r.asset_id for r in maintenance_records))} assets")

            # Get updated asset counts
            updated_assets = set()
            if sensor_points:
                updated_assets.update(set(p.asset_id for p in sensor_points))
            if maintenance_records:
                updated_assets.update(set(r.asset_id for r in maintenance_records))

            # Trigger background risk assessment update
            background_tasks.add_task(update_risk_assessments)

            return UploadResponse(
                success=len(sensor_points) > 0,
                message=f"Processed {len(sensor_points)} sensor readings and {len(maintenance_records)} maintenance records",
                records_processed=len(sensor_points) + len(maintenance_records),
                assets_updated=list(updated_assets),
                errors=all_errors,
                warnings=all_warnings,
                ingestion_report_id=report.get("report_id"),
                transformation_report=report
            )

    except Exception as e:
        logger.error(f"Upload processing error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Processing error: {str(e)}")


@app.get("/risk_summary", response_model=RiskSummaryResponse)
async def get_risk_summary():
    """
    Get risk assessment summary for all assets.

    Returns a comprehensive risk summary including:
    - Total number of assets monitored
    - Count of high-risk and critical assets
    - Detailed risk assessments for each asset
    - Recommended maintenance actions

    Each assessment includes:
    - Risk score (0-100)
    - Risk level (LOW/MEDIUM/HIGH/CRITICAL)
    - Potential failure mode
    - Recommended maintenance action
    - Confidence level in the assessment
    """
    try:
        # Check if we have any data
        if not asset_data_store:
            return RiskSummaryResponse(
                total_assets=0,
                high_risk_assets=0,
                critical_assets=0,
                assessments=[],
                generated_at=datetime.now()
            )

        # Generate risk assessments for all assets
        assessments = []
        for asset_id, sensor_data in asset_data_store.items():
            try:
                # Determine asset type (simplified - production would have asset registry)
                asset_type = determine_asset_type(asset_id)

                # Get maintenance history
                maintenance_history = maintenance_data_store.get(asset_id, [])

                # Evaluate failure modes
                failure_mode_assessments = rules_engine.evaluate_asset(
                    asset_id, asset_type, sensor_data, maintenance_history
                )

                # Compute risk assessment
                assessment = risk_scoring_service.compute_risk_assessment(
                    asset_id, asset_type, failure_mode_assessments, sensor_data, maintenance_history
                )

                assessments.append(assessment)

            except Exception as e:
                logger.error(f"Error assessing asset {asset_id}: {str(e)}")
                continue

        # Generate risk summary report
        risk_summary = reports_service.generate_risk_summary_report(assessments)

        return risk_summary

    except Exception as e:
        logger.error(f"Risk summary generation error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Risk assessment error: {str(e)}")


@app.get("/asset/{asset_id}")
async def get_asset_details(asset_id: str):
    """
    Get detailed assessment for a specific asset.

    Returns comprehensive information about an asset's condition,
    including sensor data, maintenance history, and risk assessment.
    """
    try:
        if asset_id not in asset_data_store:
            raise HTTPException(status_code=404, detail=f"Asset {asset_id} not found")

        sensor_data = asset_data_store[asset_id]
        maintenance_history = maintenance_data_store.get(asset_id, [])

        # Determine asset type
        asset_type = determine_asset_type(asset_id)

        # Generate assessment
        failure_mode_assessments = rules_engine.evaluate_asset(
            asset_id, asset_type, sensor_data, maintenance_history
        )

        assessment = risk_scoring_service.compute_risk_assessment(
            asset_id, asset_type, failure_mode_assessments, sensor_data, maintenance_history
        )

        # Get baseline information
        baselines = baseline_service.compute_baselines(sensor_data[-100:])  # Last 100 readings
        asset_baselines = baselines.get(asset_id, [])

        latest_timestamp = max(s.timestamp for s in sensor_data)
        sensor_history = _build_sensor_history(sensor_data)
        failure_mode_timeline = _build_failure_mode_timeline(
            failure_mode_assessments, latest_timestamp
        )
        baseline_bands = _build_baseline_bands(asset_baselines)

        return {
            "asset_id": asset_id,
            "asset_type": asset_type.value,
            "risk_assessment": assessment,
            "sensor_readings_count": len(sensor_data),
            "maintenance_records_count": len(maintenance_history),
            "sensor_history": sensor_history,
            "baseline_bands": baseline_bands,
            "failure_mode_timeline": failure_mode_timeline,
            "baseline_metrics": [
                {
                    "parameter": b.parameter,
                    "mean": round(b.baseline_metrics.mean, 2),
                    "std": round(b.baseline_metrics.std, 2),
                    "window_size": b.baseline_metrics.window_size
                }
                for b in asset_baselines
            ],
            "triggered_rules": [
                {
                    "rule_name": r.failure_mode_id,
                    "severity_score": r.severity_score,
                    "confidence": round(r.confidence_score, 2),
                    "description": r.explanation
                }
                for r in failure_mode_assessments
            ],
            "failure_mode_breakdown": [
                {
                    "failure_mode_id": r.failure_mode_id,
                    "stage": r.stage.value,
                    "risk_score": round(r.risk_score, 1),
                    "confidence": round(r.confidence_score, 2),
                    "skill_level_required": r.skill_level_required.value,
                    "recommended_action": r.recommended_action,
                    "explanation": r.explanation,
                    "indicators": [
                        {
                            "name": ind.name,
                            "value": ind.value,
                            "status": ind.status,
                            "evidence": ind.evidence,
                            "window_hours": ind.window_hours
                        }
                        for ind in r.indicators
                    ]
                }
                for r in failure_mode_assessments
            ],
            "last_updated": max(s.timestamp for s in sensor_data).isoformat()
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Asset details error for {asset_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Asset details error: {str(e)}")


@app.get("/health")
async def health_check():
    """Health check endpoint for monitoring."""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "assets_monitored": len(asset_data_store),
        "total_sensor_readings": sum(len(data) for data in asset_data_store.values()),
        "total_maintenance_records": sum(len(data) for data in maintenance_data_store.values())
    }


@app.get("/failure_modes/catalog")
async def get_failure_mode_catalog():
    """Return supported failure modes and engineering rationale."""
    return {
        "failure_modes": [item.model_dump() for item in rules_engine.catalog()],
        "generated_at": datetime.now().isoformat()
    }


@app.get("/ingestion/report/{report_id}")
async def get_ingestion_report(report_id: str):
    """Retrieve transformation report for an ingestion event."""
    report = ingestion_report_store.get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Ingestion report not found")
    return report


@app.post("/time/normalize", response_model=TimeNormalizationResponse)
async def normalize_time_value(payload: TimeNormalizationRequest):
    """Normalize a raw time value using deterministic time intelligence."""
    row_date = datetime.fromisoformat(payload.row_date).date() if payload.row_date else None
    default_date = datetime.fromisoformat(payload.default_date).date() if payload.default_date else None
    start_date = datetime.fromisoformat(payload.start_date).date() if payload.start_date else None

    record, _ = normalize_time(
        raw_value=payload.raw_value,
        row_date=row_date,
        file_metadata=None,
        default_date=default_date,
        start_date=start_date,
        shift_name=payload.shift_name
    )
    return TimeNormalizationResponse(
        raw_value=str(record.raw_value),
        normalized_iso=record.normalized_iso,
        confidence=record.confidence,
        assumptions=record.assumptions,
        time_class=record.time_class
    )


@app.post("/agent/time/recommendation", response_model=AgentRecommendation)
async def time_recommendation(payload: TimeRecommendationRequest):
    """Return a deterministic time resolution recommendation for a report."""
    report = ingestion_report_store.get(payload.report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Ingestion report not found")
    recommendation = time_resolution_agent.analyze(report)
    return AgentRecommendation(**recommendation)


@app.post("/agent/time/policy", response_model=ExecutionPolicyDecision)
async def time_policy_decision(payload: TimeRecommendationRequest):
    """Apply execution policy gate to a recommendation."""
    report = ingestion_report_store.get(payload.report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Ingestion report not found")
    recommendation = time_resolution_agent.analyze(report)
    decision = evaluate_execution_policy(recommendation)
    return ExecutionPolicyDecision(auto_apply=decision.auto_apply, reason=decision.reason)


@app.post("/agent/confirm_fix")
async def confirm_fix(payload: OperatorConfirmationRequest):
    """Record operator confirmation of a suggested fix."""
    record = payload.model_dump()
    operator_confirmation_store.append(record)
    return {"status": "recorded", "record": record}


@app.get("/agent/context/{asset_id}")
async def get_agent_context(asset_id: str):
    """Return historical reasoning context for operator-facing assistance."""
    return await get_copilot_context(asset_id)


@app.post("/copilot/context/{asset_id}")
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


@app.post("/copilot/query", response_model=CopilotResponse)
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

    return copilot_service.answer_query(
        asset_id=asset_id,
        role=payload.role,
        question=payload.question,
        context=context
    )


def _build_sensor_history(sensor_data: List[SensorDataPoint], limit: int = 200) -> List[Dict[str, Any]]:
    sorted_data = sorted(sensor_data, key=lambda x: x.timestamp)[-limit:]
    return [
        {
            "timestamp": point.timestamp,
            "temperature": point.temperature,
            "vibration": point.vibration,
            "alarm_frequency": point.alarm_frequency,
            "run_hours": point.run_hours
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
            "description": assessment.explanation
        })
        if assessment.stage.value in ("mid", "late"):
            events.append({
                "failure_mode_id": assessment.failure_mode_id,
                "stage": "early",
                "timestamp": latest_timestamp - timedelta(hours=window_hours),
                "description": "Early indicators first observed within trend window."
            })
        if assessment.stage.value == "late":
            events.append({
                "failure_mode_id": assessment.failure_mode_id,
                "stage": "mid",
                "timestamp": latest_timestamp - timedelta(hours=window_hours // 2),
                "description": "Mid-stage persistence established."
            })
    return sorted(events, key=lambda x: x["timestamp"])


def _build_baseline_bands(asset_baselines) -> Dict[str, Any]:
    bands = {}
    for baseline in asset_baselines:
        bands[baseline.parameter] = {
            "mean": baseline.baseline_metrics.mean,
            "std": baseline.baseline_metrics.std
        }
    return bands


def determine_asset_type(asset_id: str) -> AssetType:
    """
    Determine asset type from asset ID.

    Engineering Logic:
    - Uses naming conventions to identify asset types
    - Supports electric motors and pumps
    - Production system would have asset registry
    """
    asset_id_lower = asset_id.lower()

    if 'motor' in asset_id_lower or 'mtr' in asset_id_lower:
        return AssetType.ELECTRIC_MOTOR
    elif 'pump' in asset_id_lower or 'pmp' in asset_id_lower:
        return AssetType.PUMP
    else:
        # Default to electric motor if unclear
        return AssetType.ELECTRIC_MOTOR


async def update_risk_assessments():
    """
    Background task to update risk assessments after data upload.

    This ensures that risk assessments are kept current as new data arrives.
    """
    try:
        logger.info("Starting background risk assessment update")

        # This would typically update a database or cache
        # For this demo, we rely on the GET endpoint to compute on-demand

        logger.info("Background risk assessment update completed")

    except Exception as e:
        logger.error(f"Background risk assessment update failed: {str(e)}")


@app.on_event("startup")
async def startup_event():
    """Application startup tasks."""
    logger.info("Starting Predictive Maintenance API")
    logger.info("No machine learning - using deterministic engineering logic")


@app.on_event("shutdown")
async def shutdown_event():
    """Application shutdown tasks."""
    logger.info("Shutting down Predictive Maintenance API")


if __name__ == "__main__":
    # Run with uvicorn for development
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )
