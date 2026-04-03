from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from predictive_maintenance.live_monitoring import service


def test_live_simulation_generates_incident_and_root_cause():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="upstream_b_to_a",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=500,
        now=start,
    )

    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=80))

    assert overview["history"]
    assert overview["latest_point"] is not None
    assert len(overview["signal_states"]) == 5
    assert overview["incidents"]

    root_cause = overview["root_cause"]
    assert root_cause is not None
    assert root_cause["target_parameter"] == "a"
    assert root_cause["candidates"]
    assert root_cause["candidates"][0]["parameter"] == "b"
    assert "asset_context" in overview
    assert "data_quality" in overview
    assert "incident_timeline" in overview
    assert "role_recommended_checks" in overview
    assert "parameter_context" in overview
    assert overview["signal_states"][0]["anomaly_category"] in {
        "normal",
        "point_anomaly",
        "persistent_drift",
        "instability_variance_burst",
        "sensor_dropout_flatline",
        "communication_issue",
        "mode_transition",
    }
    assert "evidence_class" in root_cause["candidates"][0]
    assert "counter_evidence" in root_cause["candidates"][0]
    assert overview["asset_context"]["line"] == "Line 1"
    assert "why_alert_fired" in overview
    assert "role_recommended_checks" in overview
    assert "asset_id" in overview["asset_context"]
    assert "summary" in overview["data_quality"]
    assert "per_signal" in overview["data_quality"]
    assert "lead_time_ticks" in root_cause["candidates"][0]


def test_live_simulation_can_stop():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="variance_d_to_a",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=300,
        now=start,
    )

    stopped = service.stop_simulation(created["stream_id"], now=start + timedelta(seconds=20))
    assert stopped["status"] == "stopped"

    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=60))
    assert overview["running"] is False


def test_live_simulation_exposes_point_outlier_metrics():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="variance_d_to_a",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=300,
        now=start,
    )

    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=85))
    signal_d = next(item for item in overview["signal_states"] if item["parameter"] == "d")

    assert "latest_point_z" in signal_d
    assert "latest_is_outlier" in signal_d
    assert "recent_outlier_count" in signal_d
    assert signal_d["recent_outlier_count"] >= 0


def test_live_overview_includes_operational_context():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="upstream_b_to_a",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=300,
        now=start,
    )

    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=85))

    assert "asset_context" in overview
    assert "data_quality" in overview
    assert "parameter_context" in overview
    assert "timeline" in overview
    assert "recommended_checks" in overview
    assert "why_alert_fired" in overview
    assert overview["timeline"]
    assert overview["parameter_context"][0]["target"] is not None
    assert overview["why_alert_fired"]["incident_id"] is not None
    assert "threshold_rule" in overview["why_alert_fired"]
    assert overview["data_quality"]["per_signal"][0]["parameter"] in {"a", "b", "c", "d", "e"}


def test_live_incident_update_and_handoff_note():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="upstream_b_to_a",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=400,
        now=start,
    )

    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=90))
    incident_id = overview["incidents"][0]["incident_id"]

    updated = service.update_incident(
        created["stream_id"],
        incident_id,
        ack_state="acknowledged",
        owner_role="process_engineer",
        note="Checked recipe and controller state.",
        now=start + timedelta(seconds=91),
    )
    note = service.add_handoff_note(
        created["stream_id"],
        author="Night Lead",
        shift="Shift C",
        text="Watch upstream B before next grade change.",
        now=start + timedelta(seconds=92),
    )
    refreshed = service.get_overview(created["stream_id"], now=start + timedelta(seconds=93))

    assert updated["ack_state"] == "acknowledged"
    assert note["author"] == "Night Lead"
    assert refreshed["incidents"][0]["ack_state"] == "acknowledged"
    assert refreshed["handoff_notes"][0]["text"].startswith("Watch upstream B")
    assert refreshed["incidents"][0]["lifecycle"]["status"] == "acknowledged"
    assert refreshed["incidents"][0]["notes"]


def test_live_simulation_supports_handoff_notes():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="upstream_b_to_a",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=300,
        now=start,
    )

    note = service.add_handoff_note(
        created["stream_id"],
        text="Operator observed b valve hunting before the a drift.",
        author="Shift A Lead",
        shift="Night",
        now=start + timedelta(seconds=50),
    )
    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=80))

    assert note["author"] == "Shift A Lead"
    assert overview["handoff_notes"]
    assert overview["handoff_notes"][0]["text"].startswith("Operator observed")


def test_live_simulation_supports_acknowledge_and_handoff():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="upstream_b_to_a",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=500,
        now=start,
    )

    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=80))
    incident_id = overview["incidents"][0]["incident_id"]

    acknowledged = service.acknowledge_incident(
        created["stream_id"],
        incident_id,
        actor="Operator 1",
        note="Confirmed against panel alarm.",
        now=start + timedelta(seconds=81),
    )
    assert acknowledged["status"] == "acknowledged"

    note = service.add_handoff_note(
        created["stream_id"],
        author="Shift Lead",
        shift="Night",
        text="Watch parameter a during the next lot transition.",
        now=start + timedelta(seconds=82),
    )
    assert note["author"] == "Shift Lead"

    updated = service.get_overview(created["stream_id"], now=start + timedelta(seconds=83))
    assert updated["handoff_notes"]
    assert updated["handoff_notes"][0]["text"].startswith("Watch parameter a")
    assert any(event["event_type"] == "incident_acknowledged" for event in updated["incident_timeline"])


def test_live_simulation_generates_flatline_category():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="sensor_flatline_c",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=400,
        now=start,
    )

    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=90))
    signal_c = next(item for item in overview["signal_states"] if item["parameter"] == "c")

    assert signal_c["anomaly_category"] == "sensor_dropout_flatline"
    assert "c" in overview["data_quality"]["frozen_tags"]
    assert any(item["parameter"] == "c" and item["is_frozen"] for item in overview["data_quality"]["per_signal"])


def test_live_simulation_generates_communication_issue_and_escalation_owner():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    created = service.start_simulation(
        scenario_id="communication_loss_d",
        parameters=["a", "b", "c", "d", "e"],
        target_parameter="a",
        tick_seconds=1.0,
        max_points=400,
        now=start,
    )

    overview = service.get_overview(created["stream_id"], now=start + timedelta(seconds=90))
    incident = next(item for item in overview["incidents"] if item["parameter"] == "d")

    assert incident["anomaly_category"] == "communication_issue"
    assert any(item["parameter"] == "d" and item["opc_quality"] == "bad" for item in overview["data_quality"]["per_signal"])

    updated = service.update_incident(
        created["stream_id"],
        incident["incident_id"],
        ack_state="escalated",
        note="Escalating to instrumentation.",
        now=start + timedelta(seconds=91),
    )
    refreshed = service.get_overview(created["stream_id"], now=start + timedelta(seconds=92))
    refreshed_incident = next(item for item in refreshed["incidents"] if item["incident_id"] == incident["incident_id"])

    assert updated["ack_state"] == "escalated"
    assert refreshed_incident["owner_role"] == "maintenance_tech"
    assert refreshed_incident["lifecycle"]["escalated_at"] is not None
