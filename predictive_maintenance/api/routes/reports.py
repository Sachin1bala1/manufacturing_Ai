"""
routes/reports.py — [BE1 #8] Extracted from common.py
Report generation endpoints: /api/generate-pptx and /api/contact
"""
from fastapi import APIRouter, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse
from typing import List, Dict, Any
import json
import tempfile
import shutil
from pathlib import Path
from datetime import datetime

from predictive_maintenance.core.legacy import (
    GeneratePptxRequest,
    ContactRequest,
)

router = APIRouter(tags=["Reports"])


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

    import base64, io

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

    for slide_data in payload.slides or []:
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        margin = Inches(0.5)
        title_h = Inches(1.0)
        inner_w = prs.slide_width - 2 * margin
        content_top = Inches(0.2)

        add_textbox(slide, margin, content_top, inner_w, title_h,
                    slide_data.get("title", "Slide"), size=36, bold=True, align_center=True)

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
                image_stream = io.BytesIO(img_bytes)
                pic = slide.shapes.add_picture(image_stream, margin, top_after_title)
                scale = min(inner_w / pic.width, main_h / pic.height)
                pic.width = int(pic.width * scale)
                pic.height = int(pic.height * scale)
                pic.left = margin + int((inner_w - pic.width) / 2)
                pic.top = top_after_title + int((main_h - pic.height) / 2)
            except Exception:
                add_textbox(slide, margin, top_after_title, inner_w, main_h,
                            slide_data.get("text", ""), size=18)
        else:
            add_textbox(slide, margin, top_after_title, inner_w, main_h,
                        slide_data.get("text", ""), size=18)

        findings_top = top_after_title + main_h + Inches(0.1)
        findings = slide_data.get("findings") or ""
        if findings:
            add_textbox(slide, margin, findings_top, inner_w, Inches(0.3),
                        "Findings", size=20, bold=True)
            add_textbox(slide, margin, findings_top + Inches(0.35), inner_w,
                        max(findings_h - Inches(0.35), Inches(0.8)), findings, size=16)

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
    repo_root = Path(__file__).resolve().parents[4]
    submissions_path = repo_root / "ai_data_interpreter" / "backend" / "contact-form-submissions.json"
    submissions_path.parent.mkdir(parents=True, exist_ok=True)

    record = payload.model_dump()
    record["submittedAt"] = datetime.utcnow().isoformat() + "Z"

    existing: List[Dict[str, Any]] = []
    if submissions_path.exists():
        try:
            existing = json.loads(submissions_path.read_text(encoding="utf-8"))
            if not isinstance(existing, list):
                existing = []
        except Exception:
            existing = []

    existing.append(record)
    submissions_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return {"success": True}
