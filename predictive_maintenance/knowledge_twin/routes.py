"""FastAPI routes for Engineering Knowledge Twin."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Query, UploadFile, File, Form
from pydantic import BaseModel, Field

from ..db import bootstrap_schema, embedding_for_text
from ..graph.graph_store import (
    fetch_asset_graph,
    vector_search,
    write_audit_log,
)
from ..ingestion.incident_parser import ingest_incident_reports
from ..ingestion.log_parser import ingest_maintenance_logs
from ..ingestion.sop_parser import ingest_sop
from ..reasoning.failure_reasoner import recommend_action, why_failure_occurred
from ..reasoning.process_risk_engine import process_risk
from ..reasoning.sop_mapper import map_sop_for_failure


router = APIRouter(prefix="/knowledge", tags=["knowledge_twin"])


class KnowledgeQueryResponse(BaseModel):
    asset_id: str
    question: str
    deterministic_answer: dict[str, Any]
    ai_summary: str
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    confidence: float = 0.0


def _gemini_summary(payload: dict[str, Any], question: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        rec = payload.get("recommendation") or {}
        action = rec.get("action") or "No action recommendation available"
        confidence = payload.get("confidence", 0.0)
        return f"Deterministic recommendation: {action}. Confidence {confidence:.1%}."

    prompt = (
        "You are an industrial engineering assistant. Summarize only deterministic results provided. "
        "Do not add assumptions or new recommendations. "
        "Include concise evidence mention and confidence. Return plain text only.\n"
        f"Question: {question}\n"
        f"Deterministic JSON: {json.dumps(payload, default=str)}"
    )

    candidates = [
        "gemini-2.5-flash",
        "gemini-flash-latest",
        "gemini-2.5-pro",
        "gemini-pro-latest",
    ]
    for model in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.0, "topP": 0.1, "maxOutputTokens": 220},
        }
        try:
            response = httpx.post(
                url,
                params={"key": api_key},
                json=body,
                timeout=20.0,
            )
            if response.status_code >= 400:
                continue
            data = response.json()
            candidate_rows = data.get("candidates") or []
            if not candidate_rows:
                continue
            parts = ((candidate_rows[0].get("content") or {}).get("parts") or [])
            output = "\n".join([p.get("text", "") for p in parts if isinstance(p, dict)]).strip()
            if output:
                return output
        except Exception:
            continue

    rec = payload.get("recommendation") or {}
    action = rec.get("action") or "No action recommendation available"
    confidence = payload.get("confidence", 0.0)
    return f"Deterministic recommendation: {action}. Confidence {confidence:.1%}."


@router.on_event("startup")
def knowledge_startup() -> None:
    bootstrap_schema()


@router.post("/upload/logs")
async def upload_logs(file: UploadFile = File(...)) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / (file.filename or "logs.csv")
        path.write_bytes(await file.read())
        result = ingest_maintenance_logs(path)
    return {"status": "logs ingested", **result}


@router.post("/upload/sop")
async def upload_sop(
    file: UploadFile = File(...),
    sop_name: str = Form("Engineering SOP"),
    asset_type: str = Form("generic_asset"),
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / (file.filename or "sop.pdf")
        path.write_bytes(await file.read())
        result = ingest_sop(path, sop_name=sop_name, asset_type=asset_type)
    return {"status": "sop ingested", **result}


@router.post("/upload/incidents")
async def upload_incidents(file: UploadFile = File(...)) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / (file.filename or "incidents.csv")
        path.write_bytes(await file.read())
        result = ingest_incident_reports(path)
    return {"status": "incidents ingested", **result}


@router.get("/graph/{asset_id}")
def knowledge_graph(asset_id: str) -> dict[str, Any]:
    return fetch_asset_graph(asset_id)


@router.get("/recommendation/{asset_id}")
def knowledge_recommendation(asset_id: str, failure: str | None = Query(default=None)) -> dict[str, Any]:
    deterministic = recommend_action(asset_id=asset_id, detected_failure=failure)
    explanation = why_failure_occurred(asset_id=asset_id, detected_failure=failure)
    risk = process_risk(asset_id)
    sop = map_sop_for_failure(
        asset_type=None,
        failure_mode=deterministic.get("detected_failure"),
        root_cause=deterministic.get("inferred_root_cause"),
    )

    answer = {
        "asset_id": asset_id,
        "recommendation": deterministic,
        "failure_explanation": explanation,
        "risk": risk,
        "sop_mapping": sop,
    }
    ai_summary = _gemini_summary(answer, question=f"Recommendation for asset {asset_id}")
    evidence_count = len(deterministic.get("evidence") or [])
    write_audit_log(
        endpoint="/knowledge/recommendation/{asset_id}",
        query_text=f"asset_id={asset_id};failure={failure}",
        response_summary=ai_summary[:1200],
        evidence_count=evidence_count,
        confidence_score=float(deterministic.get("confidence") or 0.0),
        metadata={"asset_id": asset_id},
    )

    return {
        **answer,
        "ai_summary": ai_summary,
        "evidence": deterministic.get("evidence") or [],
        "confidence": deterministic.get("confidence") or 0.0,
    }


@router.get("/query", response_model=KnowledgeQueryResponse)
def knowledge_query(
    asset_id: str,
    q: str = Query(..., description="Engineering question"),
    failure: str | None = None,
) -> KnowledgeQueryResponse:
    recommendation = recommend_action(asset_id=asset_id, detected_failure=failure)
    explanation = why_failure_occurred(asset_id=asset_id, detected_failure=failure)
    risk = process_risk(asset_id)
    query_embedding = embedding_for_text(q)
    related_knowledge = vector_search(query_embedding, limit=6)

    deterministic = {
        "recommendation": recommendation,
        "failure_reasoning": explanation,
        "risk": risk,
        "related_knowledge": related_knowledge,
    }
    ai_summary = _gemini_summary(deterministic, question=q)

    evidence = recommendation.get("evidence") or []
    confidence = float(recommendation.get("confidence") or 0.0)
    write_audit_log(
        endpoint="/knowledge/query",
        query_text=q,
        response_summary=ai_summary[:1200],
        evidence_count=len(evidence),
        confidence_score=confidence,
        metadata={"asset_id": asset_id, "failure": failure},
    )

    return KnowledgeQueryResponse(
        asset_id=asset_id,
        question=q,
        deterministic_answer=deterministic,
        ai_summary=ai_summary,
        evidence=evidence,
        confidence=confidence,
    )

