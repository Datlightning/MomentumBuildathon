"""REST API — devices, zones, escalation, alerts, analytics + audio ingest."""

from __future__ import annotations

import uuid
import random
import base64
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, send_file

from app.services import device_sim, zone_engine, mock_data
from app import models

# Conditionally import audio ingest (may not be installed)
try:
    from app.services.ingest_audio import process_ingest_audio_bytes
    from app.services.recordings_store import resolve_safe_path
    _HAS_INGEST = True
except ImportError:
    _HAS_INGEST = False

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


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@bp.route("/health")
def health():
    return jsonify({"status": "ok"})


# ---------------------------------------------------------------------------
# Devices (GPS simulation)
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Escalation (privacy-aware)
# ---------------------------------------------------------------------------
@bp.route("/escalation/trigger", methods=["POST"])
def trigger_escalation():
    data = request.get_json(force=True)
    device_id = data.get("device_id")
    dev = device_sim.get_device(device_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404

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

    alert = {**event, "alert_id": alert_id}
    models.insert_alert(alert)
    device_sim.set_escalation_status(device_id, "escalated")

    return jsonify({"ok": True, "event": event, "alert_id": alert_id})


# ---------------------------------------------------------------------------
# Alerts (SQLite-backed)
# ---------------------------------------------------------------------------
@bp.route("/alerts")
def alerts():
    return jsonify({"alerts": models.get_active_alerts()})


@bp.route("/alerts/all")
def alerts_all():
    return jsonify({"alerts": models.get_all_alerts()})


@bp.route("/alerts/open")
def alerts_open():
    return jsonify({"alerts": mock_data.get_open_alerts()})


@bp.route("/alerts/<alert_id>/acknowledge", methods=["POST"])
def ack_alert(alert_id):
    models.update_alert_status(alert_id, "acknowledged", _now_iso())
    return jsonify({"ok": True, "alert_id": alert_id, "status": "acknowledged"})


@bp.route("/alerts/<alert_id>/ack", methods=["POST"])
def ack_alert_legacy(alert_id):
    """Legacy ack endpoint used by mometum.js."""
    ok = mock_data.acknowledge_alert(alert_id)
    if not ok:
        return jsonify({"error": "unknown_alert_id"}), 404
    return jsonify({"ok": True, "alert_id": alert_id})


@bp.route("/alerts/<alert_id>/resolve", methods=["POST"])
def resolve_alert(alert_id):
    models.update_alert_status(alert_id, "resolved", _now_iso())
    return jsonify({"ok": True, "alert_id": alert_id, "status": "resolved"})


# ---------------------------------------------------------------------------
# Events + Analytics
# ---------------------------------------------------------------------------
@bp.route("/events")
def events():
    limit = request.args.get("limit", 200, type=int)
    return jsonify({"events": models.get_events(limit)})


@bp.route("/analytics/summary")
def analytics_summary():
    return jsonify(models.get_analytics())


# ---------------------------------------------------------------------------
# Zones (from JSON config)
# ---------------------------------------------------------------------------
@bp.route("/zones")
def zones():
    return jsonify({"zones": zone_engine.load_zones()})


# ---------------------------------------------------------------------------
# NLP results + settings (mock data for original UI)
# ---------------------------------------------------------------------------
@bp.route("/nlp-results")
def nlp_results():
    limit = request.args.get("limit", default=50, type=int)
    limit = max(1, min(limit, 200))
    return jsonify({"results": mock_data.get_nlp_results(limit=limit)})


@bp.route("/settings")
def settings():
    return jsonify({"settings": mock_data.get_settings()})


# ---------------------------------------------------------------------------
# Audio Ingest — ESP32 / mic clients
# ---------------------------------------------------------------------------
def _ingest_audio_impl():
    if not _HAS_INGEST:
        return ({"error": "pipeline_unavailable", "message": "Install ML deps: pip install -r requirements.txt"}, 503)

    zone_id = request.form.get("zone_id") or request.args.get("zone_id")
    store_id = request.form.get("store_id") or "store-001"
    device_id = request.form.get("device_id") or "esp32-unknown"
    filename = "clip.wav"
    raw = None

    if request.files:
        f = request.files.get("audio") or request.files.get("file")
        if f and f.filename:
            filename = f.filename
            raw = f.read()
            zone_id = zone_id or request.form.get("zone_id")

    if raw is None and request.is_json:
        body = request.get_json(silent=True) or {}
        zone_id = zone_id or body.get("zone_id")
        store_id = body.get("store_id", store_id)
        device_id = body.get("device_id", device_id)
        b64 = body.get("audio_b64")
        filename = body.get("filename", "clip.wav")
        if b64:
            try:
                raw = base64.b64decode(b64)
            except Exception:
                return ({"error": "invalid_base64"}, 400)

    if not zone_id:
        return ({"error": "missing_zone_id", "message": "Provide zone_id"}, 400)
    if raw is None:
        return ({"error": "missing_audio", "message": "Send multipart 'audio' or JSON 'audio_b64'"}, 400)

    return process_ingest_audio_bytes(raw, zone_id=zone_id, store_id=store_id, device_id=device_id, filename=filename)


@bp.route("/recordings/<name>")
def serve_recording(name):
    if not _HAS_INGEST:
        return jsonify({"error": "not_available"}), 503
    path = resolve_safe_path(name)
    if path is None:
        return jsonify({"error": "not_found"}), 404
    return send_file(path, mimetype="audio/wav", as_attachment=False)


@bp.route("/ingest/audio", methods=["POST"])
def ingest_audio():
    payload, status = _ingest_audio_impl()
    return jsonify(payload), status


@bp.route("/ingest/telemetry", methods=["POST"])
def ingest_telemetry():
    if request.is_json:
        body = request.get_json(silent=True) or {}
        zone_id = body.get("zone_id")
    else:
        zone_id = request.form.get("zone_id")
    if not zone_id:
        return jsonify({"error": "missing_zone_id"}), 400
    mock_data.touch_zone_telemetry(zone_id)
    return jsonify({"ok": True, "zone_id": zone_id})
