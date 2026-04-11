"""REST API — devices, zones, escalation, alerts, analytics."""

import uuid
import random
from datetime import datetime, timezone
from flask import Blueprint, jsonify, request

from app.services import device_sim, zone_engine
from app import models

bp = Blueprint("api", __name__)

MOCK_SUMMARIES = [
    "Customer raised voice about coupon not scanning",
    "Heated exchange over return policy denial",
    "Customer demanding to speak with manager immediately",
    "Argument about price mismatch on shelf vs register",
    "Customer upset about long wait time in line",
    "Verbal altercation regarding defective product",
    "Customer threatening to call corporate office",
    "Dispute over expired promotional pricing",
    "Customer yelling about being overcharged",
    "Confrontation about ID check policy for alcohol",
]


def _now_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# --- Health ---
@bp.route("/health")
def health():
    return jsonify({"status": "ok"})


# --- Devices ---
@bp.route("/devices")
def devices():
    return jsonify({"devices": device_sim.get_all_devices()})


@bp.route("/device/update-location", methods=["POST"])
def update_location():
    data = request.get_json(force=True)
    dev = device_sim.update_location(data["device_id"], float(data["lat"]), float(data["lng"]))
    if not dev:
        return jsonify({"error": "unknown device"}), 404
    return jsonify({"device": dev})


@bp.route("/device/move-to-zone", methods=["POST"])
def move_to_zone():
    data = request.get_json(force=True)
    dev = device_sim.move_to_zone(data["device_id"], data["zone_id"])
    if not dev:
        return jsonify({"error": "unknown device or zone"}), 404
    return jsonify({"device": dev})


# --- Escalation ---
@bp.route("/escalation/trigger", methods=["POST"])
def trigger_escalation():
    data = request.get_json(force=True)
    device_id = data.get("device_id")
    dev = device_sim.get_device(device_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404

    # Privacy check
    if not dev["recording_enabled"]:
        block = {
            "device_id": dev["device_id"],
            "worker_id": dev["worker_id"],
            "zone_id": dev["zone_id"],
            "zone_name": dev["zone_name"],
            "timestamp": _now_iso(),
        }
        models.insert_privacy_block(block)
        return jsonify({
            "blocked": True,
            "reason": "private_zone",
            "zone": dev["zone_name"],
            "message": f"Recording disabled in {dev['zone_name']} — privacy mode active",
        }), 403

    score = data.get("score", round(random.uniform(0.55, 0.98), 2))
    summary = data.get("summary", random.choice(MOCK_SUMMARIES))
    ts = _now_iso()
    event_id = f"evt-{uuid.uuid4().hex[:10]}"
    alert_id = f"alrt-{uuid.uuid4().hex[:10]}"

    event = {
        "event_id": event_id,
        "device_id": dev["device_id"],
        "worker_id": dev["worker_id"],
        "worker_name": dev["worker_name"],
        "zone_id": dev["zone_id"],
        "zone_name": dev["zone_name"],
        "latitude": dev["lat"],
        "longitude": dev["lng"],
        "timestamp": ts,
        "escalation_score": score,
        "summary": summary,
    }
    models.insert_event(event)

    alert = {
        **event,
        "alert_id": alert_id,
    }
    models.insert_alert(alert)

    device_sim.set_escalation_status(device_id, "escalated")

    return jsonify({"ok": True, "event": event, "alert_id": alert_id})


# --- Alerts ---
@bp.route("/alerts")
def alerts():
    return jsonify({"alerts": models.get_active_alerts()})


@bp.route("/alerts/all")
def alerts_all():
    return jsonify({"alerts": models.get_all_alerts()})


@bp.route("/alerts/<alert_id>/acknowledge", methods=["POST"])
def ack_alert(alert_id):
    models.update_alert_status(alert_id, "acknowledged", _now_iso())
    return jsonify({"ok": True, "alert_id": alert_id, "status": "acknowledged"})


@bp.route("/alerts/<alert_id>/resolve", methods=["POST"])
def resolve_alert(alert_id):
    models.update_alert_status(alert_id, "resolved", _now_iso())
    return jsonify({"ok": True, "alert_id": alert_id, "status": "resolved"})


# --- Events ---
@bp.route("/events")
def events():
    limit = request.args.get("limit", 200, type=int)
    return jsonify({"events": models.get_events(limit)})


# --- Analytics ---
@bp.route("/analytics/summary")
def analytics_summary():
    return jsonify(models.get_analytics())


# --- Zones ---
@bp.route("/zones")
def zones():
    return jsonify({"zones": zone_engine.load_zones()})
