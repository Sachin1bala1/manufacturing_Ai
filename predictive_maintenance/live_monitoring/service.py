from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Deque, Dict, List, Optional
import math
import uuid

import numpy as np
import pandas as pd

DEFAULT_PARAMETERS = ["a", "b", "c", "d", "e"]
_STORE: Dict[str, "Runtime"] = {}
_LOCK = Lock()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat()


def _std(series: pd.Series) -> float:
    value = float(series.std()) if len(series) > 1 else 0.0
    return value if value > 1e-6 else 1e-6


def _scenarios() -> Dict[str, Dict[str, str]]:
    return {
        "upstream_b_to_a": {"label": "Upstream B to A drift", "description": "b drifts first, then a follows.", "expected_driver": "b"},
        "variance_d_to_a": {"label": "Variance burst on D", "description": "d becomes unstable first and a follows.", "expected_driver": "d"},
        "cascade_c_b_a": {"label": "Cascade C to B to A", "description": "c drifts first, then b, then a.", "expected_driver": "c"},
        "common_cause_a_e": {"label": "Common-cause A and E shift", "description": "A hidden state shifts a and e together.", "expected_driver": "e"},
        "sensor_flatline_c": {"label": "Sensor flatline on C", "description": "c freezes flat and a drifts later from bad feedback.", "expected_driver": "c"},
        "communication_loss_d": {"label": "Communication loss on D", "description": "d loses quality and freezes while a later drifts.", "expected_driver": "d"},
    }


def list_scenarios() -> List[Dict[str, Any]]:
    return [{"scenario_id": key, **value} for key, value in _scenarios().items()]


@dataclass
class Config:
    stream_id: str
    stream_name: str
    parameters: List[str]
    target_parameter: str
    scenario_id: str
    tick_seconds: float
    max_points: int
    started_at: datetime
    seed: int
    running: bool = True


@dataclass
class Runtime:
    config: Config
    history: Deque[Dict[str, Any]] = field(default_factory=deque)
    signal_states: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    incidents: List[Dict[str, Any]] = field(default_factory=list)
    active_incidents: Dict[str, str] = field(default_factory=dict)
    timeline: List[Dict[str, Any]] = field(default_factory=list)
    handoff_notes: List[Dict[str, Any]] = field(default_factory=list)
    last_tick_generated: int = -1


def _mode(tick: int) -> str:
    if tick < 15:
        return "startup"
    if tick < 90:
        return "steady_state"
    if tick < 110:
        return "changeover"
    return "steady_state"


def _base(index: int) -> float:
    return 40.0 + index * 8.0


def _common(tick: int, phase: float) -> float:
    return 0.35 * math.sin(tick / 10.0 + phase) + 0.12 * math.cos(tick / 18.0 + phase)


def _noise(seed: int, tick: int, index: int, scale: float = 0.35) -> float:
    return float(np.random.default_rng(seed + tick * 1009 + index * 131).normal(0.0, scale))


def _shift(ts: datetime) -> str:
    hour = ts.astimezone(timezone.utc).hour
    return "Day" if 6 <= hour < 14 else "Swing" if 14 <= hour < 22 else "Night"


def _event(runtime: Runtime, event_type: str, title: str, detail: str, event_at: datetime, **extra: Any) -> None:
    runtime.timeline.insert(0, {"event_id": f"evt_{uuid.uuid4().hex[:8]}", "event_type": event_type, "title": title, "detail": detail, "event_at": to_iso(event_at), **extra})
    del runtime.timeline[50:]


def _controls(parameters: List[str]) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for index, parameter in enumerate(parameters):
        target = _base(index)
        out[parameter] = {"target": target, "ucl": target + 3.0, "lcl": target - 3.0, "usl": target + 5.0, "lsl": target - 5.0, "golden_mean": target + 0.4}
    return out


def _adjustment(scenario_id: str, parameter: str, tick: int, values: Dict[str, float]) -> float:
    if scenario_id == "upstream_b_to_a":
        if parameter == "b" and tick >= 36: return min(10.0, (tick - 35) * 0.22)
        if parameter == "a" and tick >= 46: return max(0.0, (values.get("b", 0.0) - 45.0) * 0.95) + min(5.0, max(0, tick - 45) * 0.08)
        if parameter == "c" and tick >= 42: return min(2.0, (tick - 41) * 0.05)
    if scenario_id == "variance_d_to_a":
        if parameter == "d" and tick >= 32: return math.sin(tick * 0.8) * min(7.0, 1.5 + (tick - 31) * 0.18)
        if parameter == "a" and tick >= 50: return min(8.0, (tick - 49) * 0.18)
    if scenario_id == "cascade_c_b_a":
        if parameter == "c" and tick >= 24: return min(7.5, (tick - 23) * 0.2)
        if parameter == "b" and tick >= 34: return max(0.0, (values.get("c", 0.0) - 56.0) * 0.35)
        if parameter == "a" and tick >= 44: return max(0.0, (values.get("b", 0.0) - 49.0) * 0.45)
    if scenario_id == "common_cause_a_e":
        hidden = 0.0 if tick < 40 else min(8.0, (tick - 39) * 0.16)
        if parameter in {"a", "e"}: return hidden
        if parameter == "b": return hidden * 0.25
    if scenario_id == "sensor_flatline_c":
        if parameter == "a" and tick >= 55: return min(6.0, (tick - 54) * 0.15)
    if scenario_id == "communication_loss_d":
        if parameter == "a" and tick >= 58: return min(6.5, (tick - 57) * 0.16)
    return 0.0


def _quality_flags(scenario_id: str, parameter: str, tick: int) -> Dict[str, bool]:
    if scenario_id == "sensor_flatline_c" and parameter == "c" and tick >= 42:
        return {"is_frozen": True, "bad_quality": False}
    if scenario_id == "communication_loss_d" and parameter == "d" and tick >= 44:
        return {"is_frozen": True, "bad_quality": True}
    return {"is_frozen": False, "bad_quality": False}


def _generate(config: Config, tick: int) -> Dict[str, Any]:
    ts = config.started_at + timedelta(seconds=tick * config.tick_seconds)
    values: Dict[str, float] = {}
    for index, parameter in enumerate(config.parameters):
        flags = _quality_flags(config.scenario_id, parameter, tick)
        if flags["is_frozen"]:
            values[parameter] = round(_base(index) + _common(max(0, 41), index * 0.4), 4)
            continue
        values[parameter] = round(_base(index) + _common(tick, index * 0.4) + _adjustment(config.scenario_id, parameter, tick, values) + _noise(config.seed, tick, index), 4)
    return {"tick": tick, "timestamp": ts, "operating_mode": _mode(tick), "values": values}


def _severity(z: float, persistence: float) -> str:
    a = abs(z)
    if a >= 3.0 and persistence >= 0.8: return "critical"
    if a >= 2.5 and persistence >= 0.7: return "investigate"
    if a >= 2.0 and persistence >= 0.6: return "watch"
    return "normal"


def _anomaly(z: float, variance_ratio: float, latest_outlier: bool, persistence: float, *, is_frozen: bool = False, bad_quality: bool = False) -> str:
    if bad_quality: return "communication_issue"
    if is_frozen: return "sensor_dropout_flatline"
    if variance_ratio >= 1.8: return "instability_variance_burst"
    if latest_outlier and persistence < 0.4: return "point_anomaly"
    if abs(z) >= 2.0 and persistence >= 0.5: return "persistent_drift"
    return "normal"


def _default_owner_role(parameter: str, anomaly_category: str, target_parameter: str) -> str:
    if anomaly_category in {"communication_issue", "sensor_dropout_flatline"}:
        return "maintenance_tech"
    if parameter == target_parameter:
        return "process_engineer"
    return "controls_engineer"


def _lag_corr(candidate: pd.Series, target: pd.Series, max_lag: int = 12) -> tuple[float, int]:
    best_corr, best_lag, best_abs = 0.0, 0, 0.0
    for lag in range(0, max_lag + 1):
        valid = pd.DataFrame({"x": candidate.shift(lag), "y": target}).dropna()
        if len(valid) < 8: continue
        corr = float(valid["x"].corr(valid["y"]))
        if math.isnan(corr): continue
        if abs(corr) > best_abs: best_abs, best_corr, best_lag = abs(corr), corr, lag
    return best_corr, best_lag


def _refresh(runtime: Runtime) -> None:
    if len(runtime.history) < 30:
        return
    df = pd.DataFrame([{"tick": p["tick"], "timestamp": p["timestamp"], "operating_mode": p["operating_mode"], **p["values"]} for p in runtime.history])
    latest_mode = str(df["operating_mode"].iloc[-1])
    same_mode = df[df["operating_mode"] == latest_mode]
    recent = same_mode.tail(min(16, max(10, len(same_mode) // 6)))
    baseline = same_mode.iloc[max(0, len(same_mode) - 96): max(0, len(same_mode) - len(recent))]
    if len(baseline) < 20 or len(recent) < 8:
        recent = df.tail(min(16, max(10, len(df) // 6)))
        baseline = df.iloc[max(0, len(df) - 96): max(0, len(df) - len(recent))]
    for parameter in runtime.config.parameters:
        b = pd.to_numeric(baseline[parameter], errors="coerce").dropna()
        r = pd.to_numeric(recent[parameter], errors="coerce").dropna()
        if len(b) < 20 or len(r) < 8: continue
        flags = _quality_flags(runtime.config.scenario_id, parameter, int(df["tick"].iloc[-1]))
        latest = float(df[parameter].iloc[-1]); b_mean = float(b.mean()); r_mean = float(r.mean()); b_std = _std(b)
        z = (r_mean - b_mean) / b_std; point_z = (latest - b_mean) / b_std
        persistence = float((((r - b_mean) / b_std).abs() >= 2.0).mean()); variance_ratio = float((r.std() + 1e-6) / (b.std() + 1e-6))
        latest_outlier = abs(point_z) >= 3.0; severity = _severity(z, persistence); drift_active = severity != "normal"
        if flags["is_frozen"] or flags["bad_quality"]:
            drift_active = True
            severity = "investigate" if flags["bad_quality"] else "watch"
        first_tick = runtime.signal_states.get(parameter, {}).get("first_drift_tick")
        if drift_active and first_tick is None: first_tick = int(recent["tick"].iloc[0])
        if not drift_active: first_tick = None
        state = {"parameter": parameter, "severity": severity, "mean_shift_z": round(z, 4), "baseline_std": round(b_std, 4), "variance_ratio": round(variance_ratio, 4), "persistence": round(persistence, 4), "baseline_mean": round(b_mean, 4), "recent_mean": round(r_mean, 4), "latest_value": round(latest, 4), "latest_point_z": round(point_z, 4), "latest_is_outlier": latest_outlier, "recent_outlier_count": int((((r - b_mean) / b_std).abs() >= 3.0).sum()), "first_drift_tick": first_tick, "drift_active": drift_active, "drift_direction": "up" if z > 0.25 else "down" if z < -0.25 else "stable", "anomaly_category": _anomaly(z, variance_ratio, latest_outlier, persistence, is_frozen=flags["is_frozen"], bad_quality=flags["bad_quality"]), "operating_mode": latest_mode, "current_mode": latest_mode, "baseline_mode": latest_mode, "is_frozen": flags["is_frozen"], "bad_quality": flags["bad_quality"], "baseline_window": {"start_tick": int(baseline["tick"].iloc[0]), "end_tick": int(baseline["tick"].iloc[-1]), "sample_count": int(len(b))}}
        runtime.signal_states[parameter] = state
        active_id = runtime.active_incidents.get(parameter)
        if severity == "normal":
            if active_id:
                for incident in runtime.incidents:
                    if incident["incident_id"] == active_id and incident["status"] != "resolved":
                        incident["status"] = "resolved"; incident["updated_at"] = to_iso(utc_now()); incident["lifecycle"]["status"] = "resolved"; incident["lifecycle"]["resolved_at"] = to_iso(utc_now())
                        _event(runtime, "incident_resolved", "Incident resolved", f"{parameter} returned to normal behavior.", utc_now(), tick=runtime.last_tick_generated, parameter=parameter, severity="normal")
                runtime.active_incidents.pop(parameter, None)
            continue
        if not active_id:
            detected_at = to_iso(pd.Timestamp(df[df['tick'] == (first_tick or int(df['tick'].iloc[-1]))]['timestamp'].iloc[0]).to_pydatetime())
            incident = {"incident_id": f"inc_{uuid.uuid4().hex[:8]}", "parameter": parameter, "status": "new", "first_seen_tick": first_tick or int(df['tick'].iloc[-1]), "first_seen_at": detected_at, "current_severity": severity, "latest_mean_shift_z": round(z, 4), "latest_value": round(latest, 4), "updated_at": to_iso(utc_now()), "anomaly_category": state["anomaly_category"], "owner_role": _default_owner_role(parameter, state["anomaly_category"], runtime.config.target_parameter), "acknowledged_at": None, "acknowledged_by": None, "action_note": None, "related_mode": latest_mode, "baseline_mode": state["baseline_mode"], "notes": [], "lifecycle": {"detected_at": detected_at, "acknowledged_at": None, "escalated_at": None, "resolved_at": None, "status": "new"}}
            runtime.incidents.insert(0, incident); runtime.active_incidents[parameter] = incident["incident_id"]
            _event(runtime, "incident_detected", "Incident detected", f"{parameter} entered {severity} with category {state['anomaly_category']}.", utc_now(), tick=runtime.last_tick_generated, parameter=parameter, severity=severity)
        else:
            for incident in runtime.incidents:
                if incident["incident_id"] == active_id:
                    incident["current_severity"] = severity; incident["latest_mean_shift_z"] = round(z, 4); incident["latest_value"] = round(latest, 4); incident["updated_at"] = to_iso(utc_now()); incident["anomaly_category"] = state["anomaly_category"]; incident["related_mode"] = latest_mode; incident["baseline_mode"] = state["baseline_mode"]


def _update(runtime: Runtime, now: Optional[datetime]) -> None:
    if not runtime.config.running: return
    current = now or utc_now(); elapsed = max(0.0, (current - runtime.config.started_at).total_seconds()); max_tick = int(elapsed // runtime.config.tick_seconds)
    while runtime.last_tick_generated < max_tick:
        next_tick = runtime.last_tick_generated + 1; point = _generate(runtime.config, next_tick); prior_mode = runtime.history[-1]["operating_mode"] if runtime.history else None
        runtime.history.append(point); runtime.last_tick_generated = next_tick
        if prior_mode and prior_mode != point["operating_mode"]:
            _event(runtime, "mode_change", "Operating mode changed", f"Mode changed from {prior_mode} to {point['operating_mode']}.", point["timestamp"], tick=point["tick"])
        while len(runtime.history) > runtime.config.max_points: runtime.history.popleft()
    _refresh(runtime)


def start_simulation(*, stream_name: Optional[str] = None, parameters: Optional[List[str]] = None, target_parameter: str = "a", scenario_id: str = "upstream_b_to_a", tick_seconds: float = 1.0, max_points: int = 720, now: Optional[datetime] = None) -> Dict[str, Any]:
    if scenario_id not in _scenarios(): raise ValueError(f"Unknown scenario_id '{scenario_id}'.")
    params = [str(p).strip() for p in (parameters or DEFAULT_PARAMETERS) if str(p).strip()]
    if len(params) < 3: raise ValueError("At least 3 parameters are required.")
    if target_parameter not in params: raise ValueError("target_parameter must be one of the parameters.")
    started = now or utc_now()
    runtime = Runtime(config=Config(stream_id=f"sim_{uuid.uuid4().hex[:10]}", stream_name=stream_name or f"Live Simulation {scenario_id}", parameters=params, target_parameter=target_parameter, scenario_id=scenario_id, tick_seconds=max(0.25, float(tick_seconds)), max_points=max(180, int(max_points)), started_at=started, seed=int(started.timestamp()) % 1_000_000))
    _event(runtime, "stream_started", "Simulation started", f"Started simulation for scenario {scenario_id}.", started, actor="system")
    with _LOCK:
        _STORE[runtime.config.stream_id] = runtime
        _update(runtime, started)
    return {"stream_id": runtime.config.stream_id, "stream_name": runtime.config.stream_name, "scenario_id": runtime.config.scenario_id, "started_at": to_iso(runtime.config.started_at), "target_parameter": runtime.config.target_parameter, "parameters": runtime.config.parameters}


def stop_simulation(stream_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    runtime = get_simulation(stream_id, now); runtime.config.running = False
    _event(runtime, "stream_stopped", "Simulation stopped", "Simulation stream was stopped by the user.", now or utc_now(), tick=runtime.last_tick_generated, actor="user")
    return {"stream_id": stream_id, "status": "stopped"}


def acknowledge_incident(stream_id: str, incident_id: str, *, actor: str = "Shift Operator", note: Optional[str] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    runtime = get_simulation(stream_id, now)
    for incident in runtime.incidents:
        if incident["incident_id"] == incident_id:
            when = to_iso(now or utc_now())
            incident["status"] = "acknowledged"; incident["acknowledged_at"] = when; incident["acknowledged_by"] = actor; incident["action_note"] = note; incident["updated_at"] = when
            incident["lifecycle"]["status"] = "acknowledged"; incident["lifecycle"]["acknowledged_at"] = when
            if note:
                incident["notes"].append({"author": actor, "created_at": when, "text": note})
            _event(runtime, "incident_acknowledged", "Incident acknowledged", note or f"{incident['parameter']} acknowledged by {actor}.", now or utc_now(), tick=runtime.last_tick_generated, parameter=incident["parameter"], severity=incident["current_severity"], actor=actor)
            return {"stream_id": stream_id, "incident_id": incident_id, "status": "acknowledged"}
    raise KeyError(incident_id)


def add_handoff_note(stream_id: str, *, author: str, shift: Optional[str] = None, text: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    runtime = get_simulation(stream_id, now); text = text.strip()
    if not text: raise ValueError("Handoff note text is required.")
    note = {"note_id": f"note_{uuid.uuid4().hex[:8]}", "created_at": to_iso(now or utc_now()), "author": author.strip() or "Shift Lead", "shift": (shift or "Unknown").strip() or "Unknown", "text": text}
    runtime.handoff_notes.insert(0, note); del runtime.handoff_notes[20:]
    _event(runtime, "handoff_note", "Shift handoff note added", text, now or utc_now(), tick=runtime.last_tick_generated, actor=note["author"])
    return {"stream_id": stream_id, **note}


def _role_based_checks(target_parameter: str, candidate_parameter: Optional[str], anomaly_category: str) -> Dict[str, List[str]]:
    candidate = candidate_parameter or target_parameter
    return {
        "operator": [
            f"Verify current mode and setpoint for {target_parameter}.",
            f"Check whether {anomaly_category.replace('_', ' ')} aligns with startup, changeover, or a field alarm.",
        ],
        "controls_engineer": [
            f"Review loop behavior and recent controller output for {candidate}.",
            f"Check setpoint movement, override state, and actuator response for {candidate}.",
        ],
        "process_engineer": [
            f"Compare the current run against the baseline and golden profile for {target_parameter}.",
            f"Check recipe, lot, and upstream process changes linked to {candidate}.",
        ],
        "maintenance_tech": [
            f"Validate sensor health and communication quality for {target_parameter}.",
            f"Inspect instrumentation and final control elements associated with {candidate}.",
        ],
    }


def update_incident(
    stream_id: str,
    incident_id: str,
    *,
    ack_state: Optional[str] = None,
    owner_role: Optional[str] = None,
    note: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    actor = owner_role or "Shift Operator"
    runtime = get_simulation(stream_id, now)
    for incident in runtime.incidents:
        if incident["incident_id"] != incident_id:
            continue
        when = to_iso(now or utc_now())
        if owner_role:
            incident["owner_role"] = owner_role
        if ack_state:
            if ack_state in {"resolved", "false_alarm"}:
                incident["status"] = "resolved"
                incident["lifecycle"]["resolved_at"] = when
            else:
                incident["status"] = ack_state
                if ack_state == "escalated":
                    incident["lifecycle"]["escalated_at"] = when
                    incident["owner_role"] = "maintenance_tech" if incident["anomaly_category"] in {"communication_issue", "sensor_dropout_flatline"} else "process_engineer"
                    _event(runtime, "incident_escalated", "Incident escalated", note.strip() if note else f"{incident['parameter']} escalated for deeper review.", now or utc_now(), tick=runtime.last_tick_generated, parameter=incident["parameter"], severity=incident["current_severity"], actor=actor)
            incident["lifecycle"]["status"] = incident["status"]
            incident["updated_at"] = when
        if note and note.strip():
            incident["action_note"] = note.strip()
            incident["updated_at"] = when
            incident["acknowledged_by"] = actor
            if not incident.get("acknowledged_at"):
                incident["acknowledged_at"] = when
                incident["lifecycle"]["acknowledged_at"] = when
            incident["notes"].append({"author": actor, "created_at": when, "text": note.strip()})
        _event(runtime, "incident_updated", "Incident updated", note.strip() if note else f"{incident['parameter']} moved to {incident['status']}.", now or utc_now(), tick=runtime.last_tick_generated, parameter=incident["parameter"], severity=incident["current_severity"], actor=actor)
        return {
            "stream_id": stream_id,
            "incident_id": incident_id,
            "ack_state": incident["status"],
            "owner_role": incident["owner_role"],
            "status": incident["status"],
            "note_count": int(bool(incident.get("action_note"))),
        }
    raise KeyError(incident_id)


def get_simulation(stream_id: str, now: Optional[datetime] = None) -> Runtime:
    with _LOCK:
        runtime = _STORE.get(stream_id)
        if not runtime: raise KeyError(stream_id)
        _update(runtime, now)
        return runtime


def list_simulations(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    with _LOCK:
        for runtime in _STORE.values():
            _update(runtime, now)
            latest = runtime.history[-1] if runtime.history else None
            items.append({"stream_id": runtime.config.stream_id, "stream_name": runtime.config.stream_name, "scenario_id": runtime.config.scenario_id, "target_parameter": runtime.config.target_parameter, "running": runtime.config.running, "started_at": to_iso(runtime.config.started_at), "rows": len(runtime.history), "latest_timestamp": to_iso(latest["timestamp"]) if latest else None, "open_incidents": len([i for i in runtime.incidents if i["status"] != "resolved"])})
    items.sort(key=lambda item: item["started_at"], reverse=True)
    return items


def _root_cause(runtime: Runtime, incident: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not incident or len(runtime.history) < 30: return None
    df = pd.DataFrame([{"tick": p["tick"], **p["values"]} for p in runtime.history]).tail(80)
    target = incident["parameter"]; target_state = runtime.signal_states.get(target)
    if target_state is None or target not in df: return None
    target_onset = target_state["first_drift_tick"]; target_delta = target_state["recent_mean"] - target_state["baseline_mean"]; target_series = pd.to_numeric(df[target], errors="coerce"); candidates = []
    for parameter in runtime.config.parameters:
        if parameter == target or parameter not in runtime.signal_states: continue
        state = runtime.signal_states[parameter]; onset = state["first_drift_tick"]; corr, lag = _lag_corr(pd.to_numeric(df[parameter], errors="coerce"), target_series)
        lead_score = max(0.0, 1.0 - ((target_onset - onset) / 18.0)) if target_onset is not None and onset is not None and onset < target_onset else 0.15 if target_onset is not None and onset == target_onset else 0.0
        overlap = sum(1 for tick in df["tick"].tail(20) if target_onset is not None and onset is not None and tick >= target_onset and tick >= onset) / min(20, len(df))
        direction = 0.5 if abs(state["recent_mean"] - state["baseline_mean"]) < 1e-6 or abs(target_delta) < 1e-6 else 1.0 if math.copysign(1.0, state["recent_mean"] - state["baseline_mean"]) == math.copysign(1.0, target_delta) else 0.2
        strength = min(1.0, abs(state["mean_shift_z"]) / 3.0); score = round(0.45 * lead_score + 0.20 * min(1.0, abs(corr)) + 0.15 * overlap + 0.10 * direction + 0.10 * strength, 4)
        evidence, counter = [], []
        lead_time_ticks = (target_onset - onset) if target_onset is not None and onset is not None and onset < target_onset else None
        if lead_time_ticks is not None: evidence.append(f"{parameter} drifted {lead_time_ticks} ticks before {target}.")
        else: counter.append("Candidate did not clearly lead the target incident.")
        if abs(corr) >= 0.5: evidence.append(f"Lagged correlation is {corr:.2f} at lag {lag}.")
        else: counter.append("Lagged correlation is weak.")
        evidence_class = "likely_upstream" if lead_score >= 0.4 and abs(corr) >= 0.5 else "possible_control_response" if lead_score == 0 and abs(corr) >= 0.5 else "instrument_issue_candidate" if state["latest_is_outlier"] and not state["drift_active"] else "co_moving"
        candidates.append({"parameter": parameter, "score": score, "best_lag": lag, "lead_time_ticks": lead_time_ticks, "lagged_correlation": round(corr, 4), "lead_score": round(lead_score, 4), "persistence_overlap": round(overlap, 4), "direction_consistency": round(direction, 4), "candidate_strength": round(strength, 4), "current_severity": state["severity"], "evidence": evidence or ["Weak supporting evidence; treat as associated signal only."], "counter_evidence": counter, "evidence_class": evidence_class, "confidence_score": score, "confidence": "high" if score >= 0.7 else "medium" if score >= 0.5 else "low"})
    candidates.sort(key=lambda item: item["score"], reverse=True); top = candidates[:5]; confidence = "high" if top and top[0]["score"] >= 0.7 else "medium" if top and top[0]["score"] >= 0.5 else "low"
    return {"incident_id": incident["incident_id"], "target_parameter": target, "summary": f"Most likely driver for {target} drift is {top[0]['parameter']}." if top else f"No credible upstream driver identified yet for {target}.", "confidence": confidence, "candidates": top}


def get_overview(stream_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    runtime = get_simulation(stream_id, now); latest = runtime.history[-1] if runtime.history else None
    history = []
    for point in list(runtime.history)[-120:]:
        outliers = []
        for parameter, state in runtime.signal_states.items():
            z = (float(point["values"][parameter]) - state["baseline_mean"]) / max(state["baseline_std"], 1e-6) if state["baseline_std"] else 0.0
            if abs(z) >= 3.0: outliers.append(parameter)
        history.append({"tick": point["tick"], "timestamp": to_iso(point["timestamp"]), "operating_mode": point["operating_mode"], **point["values"], "outlier_parameters": outliers})
    target_incident = next((i for i in runtime.incidents if i["parameter"] == runtime.config.target_parameter and i["status"] != "resolved"), None) or next((i for i in runtime.incidents if i["status"] != "resolved"), None) or (runtime.incidents[0] if runtime.incidents else None)
    root_cause = _root_cause(runtime, target_incident)
    dq_age = max(0.0, (utc_now() - latest["timestamp"]).total_seconds()) if latest else 0.0
    latest_tick = latest["tick"] if latest else 0
    stale_tags = runtime.config.parameters if dq_age > max(3.0, runtime.config.tick_seconds * 4) else []
    frozen_tags = [
        parameter
        for parameter in runtime.config.parameters
        if _quality_flags(runtime.config.scenario_id, parameter, latest_tick)["is_frozen"]
        or runtime.signal_states.get(parameter, {}).get("anomaly_category") == "sensor_dropout_flatline"
    ]
    bad_quality_tags = [
        parameter
        for parameter in runtime.config.parameters
        if _quality_flags(runtime.config.scenario_id, parameter, latest_tick)["bad_quality"]
    ]
    if not runtime.config.running:
        bad_quality_tags = sorted(set(bad_quality_tags + list(runtime.config.parameters)))
    quality = {
        "tag_freshness_sec": round(dq_age, 3),
        "opc_quality": "simulated_good",
        "packet_loss_pct": 0.0,
        "latency_ms": round(runtime.config.tick_seconds * 150.0, 1),
        "clock_skew_ms": 0.0,
        "comm_state": "connected" if runtime.config.running else "stopped",
        "missing_samples": 0,
        "stale_tags": stale_tags,
        "frozen_tags": frozen_tags,
        "bad_quality_tags": bad_quality_tags,
        "summary": {
            "opc_quality": "simulated_good",
            "packet_loss_pct": 0.0,
            "latency_ms": round(runtime.config.tick_seconds * 150.0, 1),
            "clock_skew_ms": 0.0,
            "comm_state": "connected" if runtime.config.running else "stopped",
        },
        "per_signal": [
            {
                "parameter": parameter,
                "freshness_sec": round(dq_age, 3),
                "opc_quality": "bad" if parameter in bad_quality_tags else "simulated_good",
                "is_stale": parameter in stale_tags,
                "is_frozen": parameter in frozen_tags,
                "packet_loss_pct": 0.0,
                "latency_ms": round(runtime.config.tick_seconds * 150.0, 1),
                "anomaly_category": runtime.signal_states.get(parameter, {}).get("anomaly_category", "normal"),
            }
            for parameter in runtime.config.parameters
        ],
    }
    target_state = runtime.signal_states.get(runtime.config.target_parameter)
    parameter_context = []
    controls = _controls(runtime.config.parameters)
    for parameter in runtime.config.parameters:
        parameter_context.append(
            {
                "parameter": parameter,
                "classification": "response_variable" if parameter == runtime.config.target_parameter else "process_variable",
                **controls[parameter],
            }
        )
    incidents = []
    for item in runtime.incidents[:12]:
        incidents.append(
                {
                    **item,
                    "ack_state": item.get("lifecycle", {}).get("status", item["status"]),
                    "note_count": int(bool(item.get("action_note"))),
                }
            )
    signal_states = []
    for item in runtime.signal_states.values():
        state = dict(item)
        state["current_mode"] = state.pop("operating_mode")
        signal_states.append(state)
    signal_states.sort(key=lambda item: item["parameter"])
    timeline = []
    for event in runtime.timeline[:20]:
        row = dict(event)
        row["timestamp"] = row.pop("event_at")
        timeline.append(row)
    why_alert_fired = None if not target_state else {
        "incident_id": target_incident["incident_id"] if target_incident else None,
        "parameter": runtime.config.target_parameter,
        "baseline_mean": target_state["baseline_mean"],
        "current_mean": target_state["recent_mean"],
        "sigma_shift": target_state["mean_shift_z"],
        "persistence": target_state["persistence"],
        "sample_count": min(16, len(runtime.history)),
        "baseline_mode": target_state["baseline_mode"],
        "current_mode": target_state["operating_mode"],
        "anomaly_category": target_state["anomaly_category"],
        "threshold_rule": "persistent drift above 2.0 sigma with sustained persistence or variance burst threshold",
    }
    candidate_parameter = root_cause["candidates"][0]["parameter"] if root_cause and root_cause["candidates"] else None
    return {
        "stream_id": runtime.config.stream_id,
        "stream_name": runtime.config.stream_name,
        "scenario_id": runtime.config.scenario_id,
        "scenario": _scenarios()[runtime.config.scenario_id],
        "target_parameter": runtime.config.target_parameter,
        "running": runtime.config.running,
        "started_at": to_iso(runtime.config.started_at),
        "tick_seconds": runtime.config.tick_seconds,
        "parameters": runtime.config.parameters,
        "asset_context": {
            "asset_id": runtime.config.stream_id,
            "site": "Demo Plant",
            "area": "Mixing",
            "line": "Line 1",
            "unit": f"Unit-{runtime.config.scenario_id[:3].upper()}",
            "recipe": f"Recipe-{runtime.config.scenario_id[:3].upper()}",
            "batch": f"BATCH-{runtime.config.started_at.strftime('%m%d-%H%M')}",
            "mode": latest["operating_mode"] if latest else "steady_state",
            "shift": _shift(runtime.config.started_at),
            "operator": "Shift Operator A",
            "maintenance_status": "normal_watch" if runtime.incidents else "normal",
        },
        "data_quality": quality,
        "parameter_context": parameter_context,
        "latest_point": {
            "tick": latest["tick"],
            "timestamp": to_iso(latest["timestamp"]),
            "values": latest["values"],
            "mode": latest["operating_mode"],
        } if latest else None,
        "history": history,
        "signal_states": signal_states,
        "incidents": incidents,
        "timeline": timeline,
        "incident_timeline": timeline,
        "handoff_notes": runtime.handoff_notes[:10],
        "root_cause": root_cause,
        "why_alert_fired": why_alert_fired,
        "recommended_checks": _role_based_checks(
            runtime.config.target_parameter,
            candidate_parameter,
            target_incident["anomaly_category"] if target_incident else "normal",
        ),
        "role_recommended_checks": _role_based_checks(
            runtime.config.target_parameter,
            candidate_parameter,
            target_incident["anomaly_category"] if target_incident else "normal",
        ),
    }


def get_incidents(stream_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    runtime = get_simulation(stream_id, now)
    return {"stream_id": runtime.config.stream_id, "incidents": runtime.incidents}


def get_root_cause(stream_id: str, incident_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    runtime = get_simulation(stream_id, now); incident = next((i for i in runtime.incidents if i["incident_id"] == incident_id), None)
    if not incident: raise KeyError(incident_id)
    analysis = _root_cause(runtime, incident)
    return {"stream_id": runtime.config.stream_id, "incident_id": incident_id, "signal": incident["parameter"], "summary": analysis["summary"] if analysis else "No analysis", "hypotheses": [{"rank": i + 1, "signal": c["parameter"], "hypothesis": f"{c['parameter']} is a likely upstream contributor to {runtime.config.target_parameter} drift.", "score": c["score"], "confidence": max(0.15, min(0.95, c["score"])), "best_lag_samples": c["best_lag"], "lead_indicator": c["lead_score"], "lag_correlation": c["lagged_correlation"], "shift_similarity": c["persistence_overlap"], "evidence_class": c["evidence_class"], "evidence": c["evidence"], "counter_evidence": c["counter_evidence"], "countermeasures": [f"Check recent setpoint, control action, or actuator state for {c['parameter']}.", f"Validate sensor health for {c['parameter']} around incident onset."]} for i, c in enumerate((analysis or {"candidates": []})["candidates"])], "next_tests": []}
