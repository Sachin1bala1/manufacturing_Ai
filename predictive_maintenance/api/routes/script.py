"""
routes/script.py — [BE1 #8] Extracted from common.py
Python script execution endpoints: /api/exec-python and /script/run
"""
from fastapi import APIRouter, HTTPException
from typing import List, Dict, Any
import json
import subprocess

from predictive_maintenance.core.legacy import (
    _get_session_dir,
    _get_session_meta_path,
    _read_session_meta,
    _resolve_python_executable,
)
from predictive_maintenance.core.code_validator import validate_code as _ast_validate_code
from predictive_maintenance.core.legacy import (
    ExecPythonRequest,
    ScriptRunRequest,
    ScriptRunResponse,
    run_python_script,
)
import textwrap, base64, io, os, tempfile, shutil
from pathlib import Path

router = APIRouter(tags=["Script"])


@router.post("/api/exec-python")
async def exec_python(payload: ExecPythonRequest):
    """Execute AI-generated Python with cached dataset context."""
    from predictive_maintenance.core.legacy import _get_session_dir, _get_session_meta_path, _resolve_python_executable
    import subprocess, base64, io, textwrap

    session_dir = _get_session_dir(payload.sessionId)
    csv_path = session_dir / "data.csv"
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="Data for this session not found. Please upload again.")

    session_dir.mkdir(parents=True, exist_ok=True)
    plot_path = session_dir / "plot.png"
    result_path = session_dir / "result.json"
    user_code_path = session_dir / "user_code.py"
    script_path = session_dir / "script.py"

    # Validate code safety via AST before writing to disk
    rejection = _ast_validate_code(payload.code or "")
    if rejection:
        raise HTTPException(status_code=400, detail=f"Unsafe code rejected: {rejection}")

    for p in [result_path, plot_path]:
        if p.exists():
            p.unlink()

    user_code = payload.code or ""
    user_code_path.write_text(user_code if user_code.endswith("\n") else f"{user_code}\n", encoding="utf-8")

    csv_str = str(csv_path).replace("\\", "\\\\")
    plot_str = str(plot_path).replace("\\", "\\\\")
    result_str = str(result_path).replace("\\", "\\\\")
    user_code_str = str(user_code_path).replace("\\", "\\\\")
    meta_path = _get_session_meta_path(payload.sessionId)
    meta_str = str(meta_path).replace("\\", "\\\\")

    # Delegate actual subprocess execution to legacy helper which already has
    # the full sandboxed script template.
    from predictive_maintenance.core.legacy import _exec_python_sandboxed
    try:
        result_payload = _exec_python_sandboxed(
            csv_path=csv_path,
            plot_path=plot_path,
            result_path=result_path,
            script_path=script_path,
            user_code_path=user_code_path,
            meta_str=meta_str,
        )
    except Exception as exc:
        return {"success": False, "error": str(exc)}

    if plot_path.exists():
        data = base64.b64encode(plot_path.read_bytes()).decode("ascii")
        result_payload["plotData"] = f"data:image/png;base64,{data}"

    return result_payload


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
