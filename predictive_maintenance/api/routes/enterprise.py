"""
routes/enterprise.py — [BE1 #8] Extracted from common.py
Enterprise AI agent endpoints:
  POST /enterprise/action-agent/run
  POST /enterprise/root-cause-agent/run
  POST /enterprise/doe-orchestrator/run
"""
from fastapi import APIRouter, HTTPException
from typing import Any, Dict

from predictive_maintenance.core.legacy import (
    ActionAgentRequest,
    RootCauseAgentRequest,
    DoeOrchestratorRequest,
    _validate_enterprise_context,
    _build_enterprise_context,
    _fallback_action_plan,
    _fallback_root_cause,
    _fallback_doe_orchestrator,
    _enterprise_llm_json,
)
import json

router = APIRouter(prefix="/enterprise", tags=["Enterprise"])


@router.post("/action-agent/run")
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


@router.post("/root-cause-agent/run")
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


@router.post("/doe-orchestrator/run")
async def run_enterprise_doe_orchestrator(payload: DoeOrchestratorRequest):
    _validate_enterprise_context(payload)
    context = _build_enterprise_context(payload)
    fallback = _fallback_doe_orchestrator(context, payload.max_additional_runs,
                                          payload.confidence_target, payload.safety_constraints)

    prompt = (
        "You are an autonomous DOE orchestration agent for manufacturing optimization. "
        "Given the DOE results and quality targets, recommend next experiments or declare convergence. "
        "Return JSON only with keys: status, summary, next_runs, convergence_assessment, python_script. "
        "status is one of: 'converged', 'needs_more_runs', 'inconclusive'. "
        "next_runs is an array of run dicts with factor levels. "
        f"MAX_ADDITIONAL_RUNS: {payload.max_additional_runs}\n"
        f"CONFIDENCE_TARGET: {payload.confidence_target}\n"
        f"SAFETY_CONSTRAINTS: {json.dumps(payload.safety_constraints)}\n"
        f"OBJECTIVE: {payload.objective or ''}\n"
        f"CONTEXT: {json.dumps(context, default=str)}"
    )

    parsed = _enterprise_llm_json(prompt)
    if not parsed:
        return fallback

    return {
        "status": parsed.get("status") or fallback["status"],
        "summary": parsed.get("summary") or fallback["summary"],
        "next_runs": parsed.get("next_runs") or fallback["next_runs"],
        "convergence_assessment": parsed.get("convergence_assessment") or fallback["convergence_assessment"],
        "python_script": parsed.get("python_script"),
        "llm_used": True,
    }
