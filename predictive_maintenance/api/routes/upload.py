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
    _get_session_dir,
    _get_session_parquet_path,
    _write_session_meta,
)


router = APIRouter(tags=['Upload'])


def _make_runtime_dir(prefix: str) -> Path:
    base_dir = Path("predictive_maintenance") / "runtime_uploads"
    base_dir.mkdir(parents=True, exist_ok=True)
    run_dir = base_dir / f"{prefix}{uuid.uuid4().hex}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


@router.post("/api/upload")
async def upload_dataset(file: UploadFile = File(..., description="CSV or Excel dataset")):
    """Upload a dataset for the analytical workspace and cache it by session."""
    allowed_extensions = {".csv", ".xls", ".xlsx"}
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed_extensions:
        raise HTTPException(status_code=400, detail="Unsupported file type. Upload CSV or Excel.")

    temp_dir = _make_runtime_dir("upload-")
    temp_path = temp_dir / f"upload{suffix}"
    try:
        content = await file.read()
        temp_path.write_bytes(content)

        if suffix == ".csv":
            df = pd.read_csv(temp_path)
        else:
            df = pd.read_excel(temp_path)

        if df.empty:
            raise HTTPException(status_code=400, detail="No data found in file.")

        df.columns = [str(c).strip() for c in df.columns]
        session_id = uuid.uuid4().hex
        session_dir = _get_session_dir(session_id)
        session_dir.mkdir(parents=True, exist_ok=True)
        df.to_csv(session_dir / "data.csv", index=False)
        _write_session_meta(session_id, {"marked_rows": []})

        preview = df.head(5).fillna("").to_dict(orient="records")
        return {
            "sessionId": session_id,
            "fileName": file.filename,
            "rowCount": int(df.shape[0]),
            "columns": list(df.columns),
            "preview": preview,
            "markedRows": [],
        }
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)



@router.post("/api/highsize/upload")
async def upload_highsize_dataset(file: UploadFile = File(..., description="High-size CSV or Excel dataset")):
    """Upload dataset with Parquet conversion for faster paging on large files."""
    allowed_extensions = {".csv", ".xls", ".xlsx"}
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed_extensions:
        raise HTTPException(status_code=400, detail="Unsupported file type. Upload CSV or Excel.")

    temp_dir = _make_runtime_dir("upload-highsize-")
    temp_path = temp_dir / f"upload{suffix}"
    try:
        content = await file.read()
        temp_path.write_bytes(content)

        if suffix == ".csv":
            df = pd.read_csv(temp_path)
        else:
            df = pd.read_excel(temp_path)

        if df.empty:
            raise HTTPException(status_code=400, detail="No data found in file.")

        df.columns = [str(c).strip() for c in df.columns]
        session_id = uuid.uuid4().hex
        session_dir = _get_session_dir(session_id)
        session_dir.mkdir(parents=True, exist_ok=True)
        csv_path = session_dir / "data.csv"
        parquet_path = _get_session_parquet_path(session_id)
        df.to_csv(csv_path, index=False)

        storage = "csv"
        engine = "pandas_csv"
        try:
            df.to_parquet(parquet_path, index=False)
            storage = "parquet"
            engine = "duckdb_parquet" if duckdb is not None else "parquet_no_duckdb"
        except Exception as exc:
            logger.warning(f"[highsize] parquet conversion unavailable for session {session_id}: {exc}")

        _write_session_meta(session_id, {"marked_rows": [], "storage": storage, "highsize": True})

        preview = df.head(5).fillna("").to_dict(orient="records")
        return {
            "sessionId": session_id,
            "fileName": file.filename,
            "rowCount": int(df.shape[0]),
            "columns": list(df.columns),
            "preview": preview,
            "markedRows": [],
            "highsize": True,
            "storage": storage,
            "engine": engine,
        }
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)



@router.post("/upload", response_model=UploadResponse)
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
        allowed_extensions = {'.csv', '.xls', '.xlsx'}
        sensor_suffix = Path(sensor_data.filename or "").suffix.lower()
        if sensor_suffix not in allowed_extensions:
            raise HTTPException(status_code=400, detail="Sensor data must be a CSV or Excel file")

        if maintenance_logs:
            maintenance_suffix = Path(maintenance_logs.filename or "").suffix.lower()
            if maintenance_suffix not in allowed_extensions:
                raise HTTPException(status_code=400, detail="Maintenance logs must be a CSV or Excel file")

        # Use explicit cleanup so Windows file-handle delays do not surface as API 500s.
        temp_dir = _make_runtime_dir("upload-runtime-")
        try:
            sensor_file_path = os.path.join(temp_dir, f"sensor_data{sensor_suffix}")
            maintenance_file_path = (
                os.path.join(temp_dir, f"maintenance_logs{maintenance_suffix}")
                if maintenance_logs else None
            )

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
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    except Exception as e:
        logger.error(f"Upload processing error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Processing error: {str(e)}")



@router.post("/upload/batch", response_model=BatchUploadResponse)
async def upload_batch_data(
    background_tasks: BackgroundTasks,
    sensor_files: List[UploadFile] = File(..., description="Sensor data files (CSV or Excel)"),
    asset_id: Optional[str] = Form(None),
    asset_type: Optional[str] = Form(None),
    default_date: Optional[str] = Form(None),
    start_date: Optional[str] = Form(None)
):
    """
    Upload multiple sensor files and return per-file deterministic analysis results.
    """
    try:
        allowed_extensions = {'.csv', '.xls', '.xlsx'}
        parsed_default_date = datetime.fromisoformat(default_date).date() if default_date else None
        parsed_start_date = datetime.fromisoformat(start_date).date() if start_date else None

        file_results: List[FileAnalysisSummary] = []
        total_records_processed = 0
        all_assets_updated: set[str] = set()

        temp_dir = _make_runtime_dir("upload-batch-runtime-")
        try:
            for sensor_file in sensor_files:
                file_name = sensor_file.filename or "unknown"
                sensor_suffix = Path(file_name).suffix.lower()
                if sensor_suffix not in allowed_extensions:
                    file_results.append(FileAnalysisSummary(
                        file_name=file_name,
                        success=False,
                        message="Unsupported file type",
                        records_processed=0,
                        assets_updated=[],
                        errors=["Sensor data must be a CSV or Excel file"],
                        warnings=[]
                    ))
                    continue

                sensor_file_path = os.path.join(temp_dir, f"sensor_data_{Path(file_name).stem}{sensor_suffix}")
                with open(sensor_file_path, "wb") as f:
                    content = await sensor_file.read()
                    f.write(content)

                resolved_asset_id = asset_id or Path(file_name).stem.upper()
                if asset_type:
                    try:
                        resolved_asset_type = AssetType(asset_type)
                    except ValueError:
                        file_results.append(FileAnalysisSummary(
                            file_name=file_name,
                            success=False,
                            message="Invalid asset_type provided",
                            records_processed=0,
                            assets_updated=[],
                            errors=["Invalid asset_type provided"],
                            warnings=[]
                        ))
                        continue
                else:
                    resolved_asset_type = determine_asset_type(resolved_asset_id)

                sensor_points, sensor_errors, sensor_warnings, report = ingestion_service.process_sensor_file(
                    sensor_file_path,
                    resolved_asset_id,
                    resolved_asset_type,
                    default_date=parsed_default_date,
                    start_date=parsed_start_date
                )

                if asset_id is None:
                    report["assumptions"] = report.get("assumptions", []) + [
                        f"asset_id inferred from file name as {resolved_asset_id}"
                    ]
                if asset_type is None:
                    report["assumptions"] = report.get("assumptions", []) + [
                        f"asset_type inferred as {resolved_asset_type.value}"
                    ]

                ingestion_report_store[report["report_id"]] = report

                if sensor_points:
                    for point in sensor_points:
                        if point.asset_id not in asset_data_store:
                            asset_data_store[point.asset_id] = []
                        asset_data_store[point.asset_id].append(point)

                updated_assets = set(p.asset_id for p in sensor_points) if sensor_points else set()
                all_assets_updated.update(updated_assets)
                total_records_processed += len(sensor_points)

                risk_assessments = _build_risk_assessments_for_points(sensor_points)

                file_results.append(FileAnalysisSummary(
                    file_name=file_name,
                    success=len(sensor_points) > 0 and not sensor_errors,
                    message=f"Processed {len(sensor_points)} sensor readings",
                    records_processed=len(sensor_points),
                    assets_updated=list(updated_assets),
                    errors=sensor_errors,
                    warnings=sensor_warnings,
                    ingestion_report_id=report.get("report_id"),
                    risk_assessments=risk_assessments
                ))

            background_tasks.add_task(update_risk_assessments)

            return BatchUploadResponse(
                success=any(result.success for result in file_results),
                message=f"Processed {len(file_results)} files",
                files_processed=len(file_results),
                total_records_processed=total_records_processed,
                assets_updated=list(all_assets_updated),
                file_results=file_results
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    except Exception as e:
        logger.error(f"Batch upload processing error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Processing error: {str(e)}")



@router.post("/industrial/live/upload")
async def industrial_live_upload(
    file: UploadFile = File(..., description="CSV/Excel with process signals"),
    target_col: Optional[str] = Form(None),
    timestamp_col: Optional[str] = Form(None),
    stream_name: Optional[str] = Form(None),
):
    suffix = Path(file.filename or "").suffix.lower()
    temp_dir = _make_runtime_dir("industrial-live-upload-")
    try:
        path = Path(temp_dir) / f"stream{suffix}"
        path.write_bytes(await file.read())
        if suffix in {".xlsx", ".xls"}:
            df = pd.read_excel(path)
        else:
            df = pd.read_csv(path)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    if timestamp_col and timestamp_col in df.columns:
        df[timestamp_col] = pd.to_datetime(df[timestamp_col], errors="coerce")
        df = df.sort_values(timestamp_col)

    stream_id = str(uuid.uuid4())
    chosen_target = target_col if target_col in df.columns else None
    if not chosen_target:
        numeric = _numeric_cols(df)
        chosen_target = numeric[-1] if numeric else (df.columns[-1] if len(df.columns) else "")

    industrial_stream_store[stream_id] = {
        "stream_id": stream_id,
        "stream_name": stream_name or file.filename or f"stream-{stream_id[:8]}",
        "target_col": chosen_target,
        "timestamp_col": timestamp_col if timestamp_col in df.columns else None,
        "rows": int(len(df)),
        "columns": [str(c) for c in df.columns],
        "uploaded_at": datetime.utcnow().isoformat(),
        "df": df,
    }
    drivers = _compute_driver_scores(df, chosen_target, top_k=6) if chosen_target else []
    drift = _compute_drift(df)
    return _sanitize_jsonable({
        "stream_id": stream_id,
        "stream_name": industrial_stream_store[stream_id]["stream_name"],
        "rows": int(len(df)),
        "columns": [str(c) for c in df.columns],
        "target_col": chosen_target,
        "preview": df.head(5).to_dict(orient="records"),
        "drivers": drivers,
        "drift": drift,
    })



@router.post("/compare/upload")
async def compare_upload(
    baseline_file: UploadFile = File(..., description="Baseline CSV/Excel"),
    experiment_file: UploadFile = File(..., description="Experiment CSV/Excel"),
    asset_id: Optional[str] = Form(None),
    analysis_mode: Optional[str] = Form("ai_assisted")
):
    """Run baseline vs experiment comparison."""
    try:
        temp_dir = _make_runtime_dir("compare-upload-")
        try:
            baseline_path = os.path.join(temp_dir, baseline_file.filename or "baseline.csv")
            experiment_path = os.path.join(temp_dir, experiment_file.filename or "experiment.csv")
            with open(baseline_path, "wb") as handle:
                handle.write(await baseline_file.read())
            with open(experiment_path, "wb") as handle:
                handle.write(await experiment_file.read())

            report, agent_logs, warnings, errors = run_comparison(
                baseline_path,
                experiment_path,
                asset_id,
                analysis_mode=analysis_mode or "ai_assisted",
                default_date=datetime.now().date()
            )

            comparison_report_store.save(report)
            job_id = report.report_id
            comparison_job_store[job_id] = {
                "status": "completed" if not errors else "failed",
                "report": report.model_dump(),
                "agent_logs": [log.model_dump() for log in agent_logs],
                "warnings": warnings,
                "errors": errors
            }
            if errors:
                return JSONResponse(status_code=400, content={
                    "success": False,
                    "message": "Comparison failed.",
                    "errors": errors,
                    "warnings": warnings,
                    "report_id": report.report_id,
                })

            return build_response(report, warnings)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    except Exception as exc:
        logger.exception("DOE comparison failed")
        raise HTTPException(status_code=500, detail=str(exc))



@router.post("/doe/compare/upload", response_model=DOEUploadResponse)
async def doe_compare_upload(
    baseline_file: UploadFile = File(..., description="Baseline CSV/Excel"),
    experiment_file: UploadFile = File(..., description="Experiment CSV/Excel"),
    process_name: str = Form(...),
    engineer: str = Form(...),
    baseline_description: Optional[str] = Form(None),
    experiment_description: Optional[str] = Form(None),
    doe_factors: Optional[str] = Form(None),
    column_mapping: Optional[str] = Form(None),
    default_date: Optional[str] = Form(None),
    start_date: Optional[str] = Form(None),
):
    """Run DOE-ready baseline vs experiment comparison."""
    try:
        temp_dir = _make_runtime_dir("doe-upload-")
        try:
            baseline_path = os.path.join(temp_dir, baseline_file.filename or "baseline.csv")
            experiment_path = os.path.join(temp_dir, experiment_file.filename or "experiment.csv")
            with open(baseline_path, "wb") as handle:
                handle.write(await baseline_file.read())
            with open(experiment_path, "wb") as handle:
                handle.write(await experiment_file.read())

            parsed_default_date = datetime.fromisoformat(default_date).date() if default_date else None
            parsed_start_date = datetime.fromisoformat(start_date).date() if start_date else None
            try:
                factors_payload = json.loads(doe_factors) if doe_factors else {}
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="Invalid JSON for doe_factors.")
            try:
                mapping_payload = json.loads(column_mapping) if column_mapping else None
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="Invalid JSON for column_mapping.")

            report, agent_logs, warnings, errors = run_doe_comparison(
                baseline_path=baseline_path,
                experiment_path=experiment_path,
                process_name=process_name,
                engineer=engineer,
                baseline_description=baseline_description,
                experiment_description=experiment_description,
                doe_factors=factors_payload,
                column_mapping=mapping_payload,
                default_date=parsed_default_date,
                start_date=parsed_start_date,
            )

            doe_report_store.save(report)
            doe_agent_log_store[report.report_id] = [log.model_dump() for log in agent_logs]

            if errors:
                return DOEUploadResponse(
                    success=False,
                    report_id=report.report_id,
                    message="DOE comparison completed with validation issues.",
                    warnings=warnings,
                    errors=errors,
                )

            return DOEUploadResponse(
                success=True,
                report_id=report.report_id,
                message="DOE comparison completed.",
                warnings=warnings,
                errors=[],
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


