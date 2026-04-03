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
    _get_session_dir,
    _get_session_meta_path,
    _read_session_meta,
    _resolve_python_executable,
)
# [BE2 #9] AST-based code safety validator (replaces text-search _reject_unsafe_code)
from predictive_maintenance.core.code_validator import validate_code as _ast_validate_code



router = APIRouter(tags=['Common'])


@router.get("/")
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



@router.post("/api/exec-python")
async def exec_python(payload: ExecPythonRequest):
    """Execute AI-generated Python with cached dataset context."""
    session_dir = _get_session_dir(payload.sessionId)
    csv_path = session_dir / "data.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Data for this session not found. Please upload again.")

    session_dir.mkdir(parents=True, exist_ok=True)
    plot_path = session_dir / "plot.png"
    result_path = session_dir / "result.json"
    user_code_path = session_dir / "user_code.py"
    script_path = session_dir / "script.py"

    if result_path.exists():
        result_path.unlink()
    if plot_path.exists():
        plot_path.unlink()

    user_code = payload.code or ""
    user_code_path.write_text(user_code if user_code.endswith("\n") else f"{user_code}\n", encoding="utf-8")

    csv_str = str(csv_path).replace("\\", "\\\\")
    plot_str = str(plot_path).replace("\\", "\\\\")
    result_str = str(result_path).replace("\\", "\\\\")
    user_code_str = str(user_code_path).replace("\\", "\\\\")
    meta_path = _get_session_meta_path(payload.sessionId)
    meta_str = str(meta_path).replace("\\", "\\\\")

    script_body = textwrap.dedent(f"""
        RESULT_PATH = r\"{result_str}\"

        import pandas as pd
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import json
        import os
        import io
        from contextlib import redirect_stdout
        import numpy as np
        from pandas import Timedelta
        from pandas.api.types import (
            is_object_dtype,
            is_datetime64_any_dtype,
            is_datetime64tz_dtype,
            is_timedelta64_dtype,
        )

        def _noop_show(*args, **kwargs):
            return None

        plt.show = _noop_show

        def _to_seconds(value):
            arr = np.asarray(value)
            if arr.dtype == object:
                flat = arr.reshape(-1)
                series = pd.Series(flat)
                dt_candidate = pd.to_datetime(series, errors='coerce', utc=True)
                if dt_candidate.notna().sum() >= max(1, int(len(series) * 0.5)):
                    arr = dt_candidate.dt.tz_convert(None).to_numpy(dtype='datetime64[ns]').reshape(arr.shape)
                else:
                    td_candidate = pd.to_timedelta(series, errors='coerce')
                    if td_candidate.notna().sum() >= max(1, int(len(series) * 0.5)):
                        arr = td_candidate.to_numpy(dtype='timedelta64[ns]').reshape(arr.shape)
                    else:
                        return value
            if np.issubdtype(arr.dtype, np.datetime64):
                return arr.astype('datetime64[ns]').astype('float64') / 1e9
            if np.issubdtype(arr.dtype, np.timedelta64):
                return arr.astype('timedelta64[ns]').astype('float64') / 1e9
            return value

        def _wrap_temporal_ufunc(fn):
            def wrapper(a, b, *args, **kwargs):
                try:
                    if hasattr(a, 'dtype') or isinstance(a, (list, tuple)):
                        a = _to_seconds(a)
                    if hasattr(b, 'dtype') or isinstance(b, (list, tuple)):
                        b = _to_seconds(b)
                except Exception:
                    pass
                return fn(a, b, *args, **kwargs)
            return wrapper

        for _op in ('divide', 'true_divide', 'floor_divide', 'greater', 'greater_equal', 'less', 'less_equal'):
            if hasattr(np, _op):
                setattr(np, _op, _wrap_temporal_ufunc(getattr(np, _op)))

        if hasattr(np, 'diff'):
            _orig_diff = np.diff
            def _safe_diff(a, *args, **kwargs):
                try:
                    a = _to_seconds(a)
                except Exception:
                    pass
                return _orig_diff(a, *args, **kwargs)
            np.diff = _safe_diff

        if hasattr(np, 'gradient'):
            _orig_gradient = np.gradient
            def _safe_gradient(a, *args, **kwargs):
                try:
                    a = _to_seconds(a)
                except Exception:
                    pass
                return _orig_gradient(a, *args, **kwargs)
            np.gradient = _safe_gradient

        if hasattr(np, 'fft'):
            if hasattr(np.fft, 'fftfreq'):
                _orig_fftfreq = np.fft.fftfreq
                def _safe_fftfreq(n, d=1.0):
                    try:
                        d = _to_seconds(d)
                    except Exception:
                        pass
                    return _orig_fftfreq(n, d)
                np.fft.fftfreq = _safe_fftfreq
            if hasattr(np.fft, 'rfftfreq'):
                _orig_rfftfreq = np.fft.rfftfreq
                def _safe_rfftfreq(n, d=1.0):
                    try:
                        d = _to_seconds(d)
                    except Exception:
                        pass
                    return _orig_rfftfreq(n, d)
                np.fft.rfftfreq = _safe_rfftfreq

        def _timedelta_compare_wrapper(op_name):
            original = getattr(Timedelta, op_name, None)
            if original is None:
                return
            def _wrapped(self, other):
                try:
                    if isinstance(other, (int, float, np.number)):
                        other = Timedelta(seconds=float(other))
                except Exception:
                    pass
                return original(self, other)
            setattr(Timedelta, op_name, _wrapped)

        for _cmp in ('__le__', '__lt__', '__ge__', '__gt__'):
            _timedelta_compare_wrapper(_cmp)

        TEMPORAL_KEYWORDS = ('time', 'date', 'timestamp', 'datetime', 'ts')

        def _likely_temporal(name):
            lower = str(name or '').lower()
            return any(token in lower for token in TEMPORAL_KEYWORDS)

        def _convert_object_temporal_columns(frame):
            for col in frame.columns:
                series = frame[col]
                if not (is_object_dtype(series) or _likely_temporal(col)):
                    continue
                dt_candidate = pd.to_datetime(series, errors='coerce', utc=True)
                if dt_candidate.notna().sum() >= max(3, int(len(series) * 0.6)):
                    frame[col] = dt_candidate.dt.tz_convert(None)
                    continue
                td_candidate = pd.to_timedelta(series, errors='coerce')
                if td_candidate.notna().sum() >= max(3, int(len(series) * 0.6)):
                    frame[col] = td_candidate

        def _datetime_series_to_seconds(series):
            arr = series
            if is_datetime64tz_dtype(arr):
                arr = arr.dt.tz_convert('UTC').dt.tz_localize(None)
            arr = arr.astype('datetime64[ns]')
            sec = arr.view('int64').astype('float64') / 1e9
            mask = series.isna()
            if mask.any():
                sec[mask.to_numpy()] = np.nan
            return pd.Series(sec, index=series.index)

        def _timedelta_series_to_seconds(series):
            td = series.astype('timedelta64[ns]')
            sec = td.view('int64').astype('float64') / 1e9
            mask = series.isna()
            if mask.any():
                sec[mask.to_numpy()] = np.nan
            return pd.Series(sec, index=series.index)

        def _normalize_temporal_columns(frame):
            for col in frame.columns:
                series = frame[col]
                if is_datetime64_any_dtype(series) or is_datetime64tz_dtype(series):
                    backup_col = f"{{col}}_datetime"
                    if backup_col not in frame.columns:
                        frame[backup_col] = series
                    ts_col = f"{{col}}_ts"
                    frame[ts_col] = _datetime_series_to_seconds(series)
                    frame[col] = frame[ts_col]
                elif is_timedelta64_dtype(series):
                    backup_col = f"{{col}}_timedelta"
                    if backup_col not in frame.columns:
                        frame[backup_col] = series
                    sec_col = f"{{col}}_seconds"
                    frame[sec_col] = _timedelta_series_to_seconds(series)
                    frame[col] = frame[sec_col]

        output = {{}}
        debug_output = io.StringIO()

        try:
            df = pd.read_csv(r\"{csv_str}\")
            marked_indices = []
            try:
                if os.path.exists(r\"{meta_str}\"):
                    with open(r\"{meta_str}\", 'r', encoding='utf-8') as mf:
                        _meta = json.load(mf)
                    marked_indices = [int(i) for i in (_meta.get('marked_rows') or []) if int(i) >= 0 and int(i) < len(df)]
            except Exception:
                marked_indices = []
            df['__marked__'] = False
            if marked_indices:
                df.loc[marked_indices, '__marked__'] = True
            MARKED_INDICES = marked_indices
            debug_output.write(\"---\\nInitial DataFrame Info---\\n\")
            df.info(buf=debug_output)
            debug_output.write(\"\\n--- Initial DataFrame Head ---\\n\")
            debug_output.write(df.head(3).to_string()[:2000])

            if 'time' in df.columns:
                try:
                    df['time'] = pd.to_datetime(df['time'], unit='d', origin='1899-12-30')
                except (ValueError, TypeError):
                    try:
                        df['time'] = pd.to_datetime(df['time'])
                    except (ValueError, TypeError):
                        pass

            if 'value' in df.columns:
                df['value'] = pd.to_numeric(df['value'], errors='coerce')
                df.dropna(subset=['value'], inplace=True)

            _convert_object_temporal_columns(df)
            _normalize_temporal_columns(df)

            debug_output.write(\"\\n\\n--- Processed DataFrame Info ---\\n\")
            df.info(buf=debug_output)
            debug_output.write(\"\\n--- Processed DataFrame Head ---\\n\")
            debug_output.write(df.head(3).to_string()[:2000])

            stdout_capture = io.StringIO()
            with redirect_stdout(stdout_capture):
                user_code_file = r\"{user_code_str}\"
                with open(user_code_file, 'r', encoding='utf-8') as f:
                    user_code = f.read()
                exec(compile(user_code, user_code_file, 'exec'), globals(), locals())

            output['success'] = True
            output['output'] = stdout_capture.getvalue()

            if plt.get_fignums():
                plt.savefig(r\"{plot_str}\")
                output['plot'] = 'plot.png'
                plt.close('all')

            output['debug'] = debug_output.getvalue()
            with open(RESULT_PATH, 'w', encoding='utf-8') as _result_file:
                json.dump(output, _result_file, default=repr)
            print(\"__RESULT_WRITTEN__\")
        except Exception as e:
            import traceback
            output = {{
                'error': str(e),
                'traceback': traceback.format_exc(),
                'success': False
            }}
            output['debug'] = ''
            with open(RESULT_PATH, 'w', encoding='utf-8') as _result_file:
                json.dump(output, _result_file, default=repr)
            print(\"__RESULT_WRITTEN__\")
    """)

    script_path.write_text(script_body, encoding="utf-8")
    env = os.environ.copy()
    env["MPLBACKEND"] = "Agg"

    try:
        result = subprocess.run(
            [_resolve_python_executable(), str(script_path)],
            cwd=str(session_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception as exc:
        return {"success": False, "error": str(exc)}

    result_payload: Dict[str, Any]
    if result_path.exists():
        try:
            result_payload = json.loads(result_path.read_text(encoding="utf-8"))
        except Exception as exc:
            result_payload = {"success": False, "error": f"Failed to parse Python output: {exc}"}
    else:
        try:
            result_payload = json.loads(result.stdout)
        except Exception:
            result_payload = {
                "success": False,
                "error": "Failed to parse Python script output.",
                "details": result.stdout,
                "stderr": result.stderr,
            }

    if plot_path.exists():
        data = base64.b64encode(plot_path.read_bytes()).decode("ascii")
        result_payload["plotData"] = f"data:image/png;base64,{data}"

    return result_payload



@router.post("/api/generate-pptx")
async def generate_pptx(payload: GeneratePptxRequest, background_tasks: BackgroundTasks):
    """Generate a PPTX file from slide JSON."""
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from pptx.enum.text import PP_ALIGN
        from PIL import Image
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Missing PPTX dependencies: {exc}") from exc

    temp_dir = Path(tempfile.mkdtemp(prefix="pptx-"))
    pptx_path = temp_dir / "presentation.pptx"

    prs = Presentation()

    def add_textbox(slide, left, top, width, height, text, size=18, bold=False, align_center=False):
        box = slide.shapes.add_textbox(left, top, width, height)
        tf = box.text_frame
        tf.clear()
        p = tf.paragraphs[0]
        run = p.add_run()
        run.text = text or ""
        font = run.font
        font.size = Pt(size)
        font.bold = bold
        if align_center:
            p.alignment = PP_ALIGN.CENTER
        return box

    for idx, slide_data in enumerate(payload.slides or []):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        margin = Inches(0.5)
        title_h = Inches(1.0)
        inner_w = prs.slide_width - 2 * margin
        content_top = Inches(0.2)

        add_textbox(
            slide,
            margin,
            content_top,
            inner_w,
            title_h,
            slide_data.get("title", "Slide"),
            size=36,
            bold=True,
            align_center=True,
        )

        top_after_title = content_top + title_h + Inches(0.2)
        total_rem = prs.slide_height - top_after_title - Inches(0.3)
        main_h = int(total_rem * 0.7)
        findings_h = int(total_rem - main_h)

        img_b64 = slide_data.get("imageBase64")
        if isinstance(img_b64, str) and len(img_b64) > 10:
            try:
                if "," in img_b64:
                    img_b64 = img_b64.split(",", 1)[1]
                img_bytes = base64.b64decode(img_b64)
                image = Image.open(io.BytesIO(img_bytes))
                img_width, img_height = image.size
                image_stream = io.BytesIO(img_bytes)
                pic = slide.shapes.add_picture(image_stream, margin, top_after_title)
                max_h = main_h
                max_w = inner_w
                scale = min(max_w / pic.width, max_h / pic.height)
                pic.width = int(pic.width * scale)
                pic.height = int(pic.height * scale)
                pic.left = margin + int((inner_w - pic.width) / 2)
                pic.top = top_after_title + int((main_h - pic.height) / 2)
            except Exception:
                add_textbox(slide, margin, top_after_title, inner_w, main_h, slide_data.get("text", ""), size=18)
        else:
            add_textbox(slide, margin, top_after_title, inner_w, main_h, slide_data.get("text", ""), size=18)

        findings_top = top_after_title + main_h + Inches(0.1)
        findings = slide_data.get("findings") or ""
        if findings:
            add_textbox(slide, margin, findings_top, inner_w, Inches(0.3), "Findings", size=20, bold=True)
            add_textbox(
                slide,
                margin,
                findings_top + Inches(0.35),
                inner_w,
                max(findings_h - Inches(0.35), Inches(0.8)),
                findings,
                size=16,
            )

    if len(prs.slides) == 0:
        prs.slides.add_slide(prs.slide_layouts[5])

    prs.save(str(pptx_path))
    background_tasks.add_task(shutil.rmtree, temp_dir, ignore_errors=True)
    return FileResponse(
        path=str(pptx_path),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename="analysis-presentation.pptx",
    )



@router.post("/api/contact")
async def submit_contact(payload: ContactRequest):
    """Store contact form submissions in JSON."""
    repo_root = Path(__file__).resolve().parents[3]
    submissions_path = repo_root / "ai_data_interpreter" / "backend" / "contact-form-submissions.json"
    submissions_path.parent.mkdir(parents=True, exist_ok=True)

    record = payload.model_dump()
    record["submittedAt"] = datetime.utcnow().isoformat() + "Z"

    if submissions_path.exists():
        try:
            existing = json.loads(submissions_path.read_text(encoding="utf-8"))
            if not isinstance(existing, list):
                existing = []
        except Exception:
            existing = []
    else:
        existing = []

    existing.append(record)
    submissions_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return {"success": True}



@router.get("/risk_summary", response_model=RiskSummaryResponse)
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



@router.get("/asset/{asset_id}")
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



@router.get("/health")
async def health_check():
    """Health check endpoint for monitoring."""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "assets_monitored": len(asset_data_store),
        "total_sensor_readings": sum(len(data) for data in asset_data_store.values()),
        "total_maintenance_records": sum(len(data) for data in maintenance_data_store.values())
    }



@router.get("/failure_modes/catalog")
async def get_failure_mode_catalog():
    """Return supported failure modes and engineering rationale."""
    return {
        "failure_modes": [item.model_dump() for item in rules_engine.catalog()],
        "generated_at": datetime.now().isoformat()
    }



@router.get("/ingestion/report/{report_id}")
async def get_ingestion_report(report_id: str):
    """Retrieve transformation report for an ingestion event."""
    report = ingestion_report_store.get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Ingestion report not found")
    return report



@router.post("/time/normalize", response_model=TimeNormalizationResponse)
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



@router.post("/script/run", response_model=ScriptRunResponse)
async def run_script(payload: ScriptRunRequest):
    """Execute a Python script and return outputs."""
    try:
        code = payload.code
        if payload.session_id:
            session_dir = _get_session_dir(payload.session_id)
            csv_path = session_dir / "data.csv"
            if not csv_path.exists():
                raise HTTPException(status_code=404, detail="Data for this session not found. Please upload again.")
            rejection = _ast_validate_code(code)

            if rejection:
                raise HTTPException(status_code=400, detail=f"Unsafe script rejected. {rejection}")
            marked_rows: List[int] = []
            try:
                meta = _read_session_meta(payload.session_id)
                marked_rows = [int(i) for i in (meta.get("marked_rows") or [])]
            except Exception:
                marked_rows = []
            prelude = (
                "import pandas as pd\n"
                "import numpy as np\n"
                "import matplotlib\n"
                "matplotlib.use('Agg')\n"
                "import matplotlib.pyplot as plt\n"
                "import warnings\n"
                "warnings.filterwarnings('ignore', message='.*FigureCanvasAgg is non-interactive.*')\n"
                "def _noop_show(*args, **kwargs):\n"
                "    return None\n"
                "plt.show = _noop_show\n"
                f"df = pd.read_csv(r\"{str(csv_path)}\")\n"
                f"MARKED_INDICES = {json.dumps(marked_rows)}\n"
                "if '__marked__' not in df.columns:\n"
                "    df['__marked__'] = False\n"
                "if MARKED_INDICES:\n"
                "    valid_idx = [i for i in MARKED_INDICES if 0 <= int(i) < len(df)]\n"
                "    if valid_idx:\n"
                "        df.loc[valid_idx, '__marked__'] = True\n"
            )
            postlude = ""
            if payload.persist_changes:
                postlude = (
                    "\nif isinstance(df, pd.DataFrame):\n"
                    "    for _helper in ['__marked__', '__row_index__']:\n"
                    "        if _helper in df.columns:\n"
                    "            df.drop(columns=[_helper], inplace=True)\n"
                    f"    df.to_csv(r\"{str(csv_path)}\", index=False)\n"
                    "    print(f\"__DATAFRAME_PERSISTED__ rows={len(df)} cols={len(df.columns)}\")\n"
                )
            code = f"{prelude}\n{code}\n{postlude}"
        result = run_python_script(code, timeout_sec=payload.timeout_sec or 20)
        return ScriptRunResponse(**result)
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=408, detail="Script execution timed out.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))



@router.post("/enterprise/action-agent/run")
async def run_enterprise_action_agent(payload: ActionAgentRequest):
    _validate_enterprise_context(payload)
    context = _build_enterprise_context(payload)
    fallback = _fallback_action_plan(context, payload.horizon_days, payload.constraints)

    prompt = (
        "You are a senior manufacturing action-planning agent. "
        "Generate a practical closed-loop action plan from the provided engineering context. "
        "Return JSON only with keys: summary, actions, monitoring_plan, python_script. "
        "actions must be an array of objects with keys: action_id, title, owner_role, due_days, priority, "
        "expected_impact, kpis, rationale. "
        "python_script is optional and, if present, must run standalone and create one plot image. "
        f"CONSTRAINTS: {json.dumps(payload.constraints)}\n"
        f"HORIZON_DAYS: {payload.horizon_days}\n"
        f"OBJECTIVE: {payload.objective or ''}\n"
        f"NOTES: {payload.notes or ''}\n"
        f"CONTEXT: {json.dumps(context, default=str)}"
    )

    parsed = _enterprise_llm_json(prompt)
    if not parsed:
        return fallback

    return {
        "summary": parsed.get("summary") or fallback["summary"],
        "actions": parsed.get("actions") or fallback["actions"],
        "monitoring_plan": parsed.get("monitoring_plan") or fallback["monitoring_plan"],
        "python_script": parsed.get("python_script"),
        "llm_used": True,
    }



@router.post("/enterprise/root-cause-agent/run")
async def run_enterprise_root_cause_agent(payload: RootCauseAgentRequest):
    _validate_enterprise_context(payload)
    context = _build_enterprise_context(payload)
    fallback = _fallback_root_cause(context, payload.symptom, payload.role)

    prompt = (
        "You are a manufacturing root-cause AI agent combining 5-Why and FMEA style reasoning. "
        "Use only given context and avoid fabricated facts. "
        "Return JSON only with keys: summary, causal_graph, hypotheses, next_tests, python_script. "
        "causal_graph must contain nodes and edges arrays. "
        "hypotheses must include rank, hypothesis, confidence, evidence, countermeasures. "
        "python_script is optional and, if present, must run standalone and produce one diagnostic chart. "
        f"ROLE: {payload.role}\n"
        f"SYMPTOM: {payload.symptom}\n"
        f"OBJECTIVE: {payload.objective or ''}\n"
        f"NOTES: {payload.notes or ''}\n"
        f"CONTEXT: {json.dumps(context, default=str)}"
    )

    parsed = _enterprise_llm_json(prompt)
    if not parsed:
        return fallback

    causal_graph = parsed.get("causal_graph") or fallback["causal_graph"]
    if not isinstance(causal_graph, dict):
        causal_graph = fallback["causal_graph"]

    return {
        "summary": parsed.get("summary") or fallback["summary"],
        "causal_graph": causal_graph,
        "hypotheses": parsed.get("hypotheses") or fallback["hypotheses"],
        "next_tests": parsed.get("next_tests") or fallback["next_tests"],
        "python_script": parsed.get("python_script"),
        "llm_used": True,
    }


