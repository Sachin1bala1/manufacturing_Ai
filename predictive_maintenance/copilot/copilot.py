"""
Engineering copilot for deterministic explanation and troubleshooting.
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

import httpx

from ..models.data_models import CopilotResponse, CopilotEvidence


class CopilotService:
    """Builds context and queries Gemini with strict guardrails."""

    def __init__(self, log_path: Optional[Path] = None):
        self.log_path = log_path or Path("predictive_maintenance") / "logs" / "copilot.log"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.model = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")

    def build_context(self, asset_id: str, asset_type: str,
                      sensor_history: List[Dict[str, Any]],
                      maintenance_history: List[Dict[str, Any]],
                      risk_assessment: Dict[str, Any],
                      failure_mode_breakdown: List[Dict[str, Any]],
                      baseline_bands: Dict[str, Any],
                      failure_mode_timeline: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "asset": {
                "asset_id": asset_id,
                "asset_type": asset_type
            },
            "risk_assessment": risk_assessment,
            "failure_mode_breakdown": failure_mode_breakdown,
            "failure_mode_timeline": failure_mode_timeline,
            "indicator_trends": {
                "sensor_history": sensor_history,
                "baseline_bands": baseline_bands
            },
            "maintenance_history": maintenance_history
        }

    def answer_query(self, asset_id: str, role: str, question: str,
                     context: Dict[str, Any]) -> CopilotResponse:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            response = self._deterministic_fallback(role, question, context)
            self._log_interaction(asset_id, role, question, response, context)
            return response

        prompt = self._build_prompt(role, question, context)
        try:
            model_response = self._query_gemini(api_key, prompt)
            parsed = self._parse_model_response(model_response)
            if parsed:
                response = CopilotResponse(**parsed)
            else:
                response = self._deterministic_fallback(role, question, context)
        except Exception:
            response = self._deterministic_fallback(role, question, context)

        self._log_interaction(asset_id, role, question, response, context)
        return response

    def _build_prompt(self, role: str, question: str, context: Dict[str, Any]) -> str:
        instructions = (
            "You are an engineering copilot. Use ONLY the provided system data. "
            "Never invent causes or override deterministic results. "
            "Cite evidence with specific data references. "
            "If insufficient data, say so. "
            "If multiple hypotheses exist, list them with probabilities derived from provided scores. "
            "Return JSON only with keys: summary, evidence_used, suggested_next_checks, "
            "confidence_disclaimer, decision_support, hypotheses."
        )
        payload = json.dumps({
            "role": role,
            "question": question,
            "context": context
        }, default=str)
        return f"{instructions}\n\nDATA:\n{payload}"

    def _query_gemini(self, api_key: str, prompt: str) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        headers = {"Content-Type": "application/json"}
        body = {
            "contents": [
                {"parts": [{"text": prompt}]}
            ],
            "generationConfig": {
                "temperature": 0.1,
                "topP": 0.8,
                "maxOutputTokens": 1024
            }
        }
        with httpx.Client(timeout=20.0) as client:
            response = client.post(url, params={"key": api_key}, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]

    def _parse_model_response(self, text: str) -> Optional[Dict[str, Any]]:
        try:
            return json.loads(text)
        except Exception:
            return None

    def _deterministic_fallback(self, role: str, question: str,
                                context: Dict[str, Any]) -> CopilotResponse:
        breakdown = context.get("failure_mode_breakdown", [])
        if not breakdown:
            return CopilotResponse(
                summary="Insufficient data to explain the alert. No failure modes are currently triggered.",
                evidence_used=[CopilotEvidence(source="system", detail="No failure mode breakdown available")],
                suggested_next_checks=["Verify sensor connectivity and upload recent data."],
                confidence_disclaimer="Low confidence due to insufficient data."
            )

        top_mode = sorted(breakdown, key=lambda x: x.get("risk_score", 0), reverse=True)[0]
        evidence = [
            CopilotEvidence(
                source="failure_mode_breakdown",
                detail=f"{top_mode.get('failure_mode_id')} stage {top_mode.get('stage')} with risk {top_mode.get('risk_score')}"
            )
        ]
        for indicator in top_mode.get("indicators", [])[:3]:
            evidence.append(CopilotEvidence(
                source="indicator",
                detail=f"{indicator.get('name')} is {indicator.get('status')} ({indicator.get('evidence')})"
            ))

        hypotheses = []
        total = sum(m.get("risk_score", 0) for m in breakdown) or 1.0
        for mode in breakdown:
            hypotheses.append({
                "failure_mode_id": mode.get("failure_mode_id"),
                "probability": round(mode.get("risk_score", 0) / total, 2)
            })

        return CopilotResponse(
            summary=(
                f"For {role}, the highest-risk mode is {top_mode.get('failure_mode_id')} "
                f"at {top_mode.get('stage')} stage. {top_mode.get('explanation')}"
            ),
            evidence_used=evidence,
            suggested_next_checks=[
                top_mode.get("recommended_action", "Verify asset condition and review recent sensor trends.")
            ],
            confidence_disclaimer="Deterministic summary based on current sensor data and rule outputs.",
            hypotheses=hypotheses
        )

    def _log_interaction(self, asset_id: str, role: str, question: str,
                         response: CopilotResponse, context: Dict[str, Any]) -> None:
        record = {
            "timestamp": datetime.utcnow().isoformat(),
            "asset_id": asset_id,
            "role": role,
            "question": question,
            "response": response.model_dump(),
            "context_summary": {
                "failure_modes": [m.get("failure_mode_id") for m in context.get("failure_mode_breakdown", [])],
                "risk_score": context.get("risk_assessment", {}).get("risk_score")
            }
        }
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
