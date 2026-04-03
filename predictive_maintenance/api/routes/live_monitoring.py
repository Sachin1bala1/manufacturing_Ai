from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from predictive_maintenance.live_monitoring import service


router = APIRouter(tags=["Live Monitoring"])


class LiveSimulationStartRequest(BaseModel):
    stream_name: Optional[str] = None
    parameters: List[str] = Field(default_factory=lambda: ["a", "b", "c", "d", "e"])
    target_parameter: str = "a"
    scenario_id: str = "upstream_b_to_a"
    tick_seconds: float = Field(default=1.0, ge=0.25, le=30.0)
    max_points: int = Field(default=720, ge=180, le=5000)


class LiveIncidentActionRequest(BaseModel):
    ack_state: Optional[str] = None
    owner_role: Optional[str] = None
    note: Optional[str] = None


class LiveIncidentAcknowledgeRequest(BaseModel):
    actor: str = "Shift Operator"
    note: Optional[str] = None


class LiveHandoffNoteRequest(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    author: str = Field(default="Shift Lead", min_length=2, max_length=80)
    shift: Optional[str] = Field(default=None, max_length=40)


@router.get("/industrial/live/sim/scenarios")
async def industrial_live_simulation_scenarios() -> Dict[str, List[Dict[str, Any]]]:
    return {"scenarios": service.list_scenarios()}


@router.get("/industrial/live/sim/streams")
async def industrial_live_simulation_streams() -> Dict[str, List[Dict[str, Any]]]:
    return {"streams": service.list_simulations()}


@router.post("/industrial/live/sim/start")
async def industrial_live_simulation_start(payload: LiveSimulationStartRequest) -> Dict[str, Any]:
    try:
        return service.start_simulation(
            stream_name=payload.stream_name,
            parameters=payload.parameters,
            target_parameter=payload.target_parameter,
            scenario_id=payload.scenario_id,
            tick_seconds=payload.tick_seconds,
            max_points=payload.max_points,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/industrial/live/sim/stop/{stream_id}")
async def industrial_live_simulation_stop(stream_id: str) -> Dict[str, Any]:
    try:
        return service.stop_simulation(stream_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Simulation stream not found.")


@router.get("/industrial/live/sim/overview/{stream_id}")
async def industrial_live_simulation_overview(stream_id: str) -> Dict[str, Any]:
    try:
        return service.get_overview(stream_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Simulation stream not found.")


@router.get("/industrial/live/incidents/{stream_id}")
async def industrial_live_simulation_incidents(stream_id: str) -> Dict[str, Any]:
    try:
        return service.get_incidents(stream_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Simulation stream not found.")


@router.get("/industrial/live/root-cause/{stream_id}/{incident_id}")
async def industrial_live_simulation_root_cause(stream_id: str, incident_id: str) -> Dict[str, Any]:
    try:
        return service.get_root_cause(stream_id, incident_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Simulation stream or incident not found.")


@router.post("/industrial/live/incident/{stream_id}/{incident_id}")
async def industrial_live_simulation_incident_action(
    stream_id: str,
    incident_id: str,
    payload: LiveIncidentActionRequest,
) -> Dict[str, Any]:
    try:
        return service.update_incident(
            stream_id,
            incident_id,
            ack_state=payload.ack_state,
            owner_role=payload.owner_role,
            note=payload.note,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Simulation stream or incident not found.")


@router.post("/industrial/live/handoff/{stream_id}")
@router.post("/industrial/live/sim/handoff/{stream_id}")
async def industrial_live_simulation_handoff(stream_id: str, payload: LiveHandoffNoteRequest) -> Dict[str, Any]:
    try:
        return service.add_handoff_note(
            stream_id,
            author=payload.author,
            shift=payload.shift,
            text=payload.text,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Simulation stream not found.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/industrial/live/sim/incidents/{stream_id}/{incident_id}/acknowledge")
async def industrial_live_simulation_acknowledge(
    stream_id: str,
    incident_id: str,
    payload: LiveIncidentAcknowledgeRequest,
) -> Dict[str, Any]:
    try:
        return service.acknowledge_incident(stream_id, incident_id, actor=payload.actor, note=payload.note)
    except KeyError:
        raise HTTPException(status_code=404, detail="Simulation stream or incident not found.")
