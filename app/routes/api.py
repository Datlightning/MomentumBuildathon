"""
JSON API consumed by the browser (fetch) and ESP32 / mock clients.

Ingest runs local STT + transformer sentiment when optional ML deps are installed.
"""

from __future__ import annotations

import base64
import io

from flask import Blueprint, current_app, jsonify, request, send_file

from app.services import mock_data
from app.services.recordings_store import resolve_safe_path, save_uploaded_wav

bp = Blueprint("api", __name__)


@bp.route("/health")
def health():
    """Load balancer / ESP32 connectivity check (spec §4.2)."""
    return jsonify({"status": "ok", "source": "mock"})


@bp.route("/zones")
def zones():
    """Zone list with tension scores for dashboard + zones page."""
    return jsonify({"zones": mock_data.get_zones()})


@bp.route("/nlp-results")
def nlp_results():
    """
    Recent NLP rows: transcript, sentiment score/magnitude, topics, backends.

    Query params (future): ?zone_id= &limit=
    """
    limit = request.args.get("limit", default=50, type=int)
    limit = max(1, min(limit, 200))
    return jsonify({"results": mock_data.get_nlp_results(limit=limit)})


@bp.route("/alerts/open")
def alerts_open():
    """Unacknowledged alerts — manager inbox + browser notification source."""
    return jsonify({"alerts": mock_data.get_open_alerts()})


@bp.route("/alerts")
def alerts_history():
    """Full history including acknowledged."""
    return jsonify({"alerts": mock_data.get_alerts_history()})


@bp.route("/alerts/<alert_id>/ack", methods=["POST"])
def acknowledge_alert(alert_id: str):
    """
    Acknowledge alert (demo: in-memory only).

    TODO: Persist acknowledged_at in DB; optional SSE push to other manager tabs.
    """
    ok = mock_data.acknowledge_alert(alert_id)
    if not ok:
        return jsonify({"error": "unknown_alert_id"}), 404
    return jsonify({"ok": True, "alert_id": alert_id})


@bp.route("/settings")
def settings():
    """Current UI-facing settings snapshot."""
    return jsonify({"settings": mock_data.get_settings()})


# ---------------------------------------------------------------------------
# Ingest — ESP32 / mock_esp32_client.py (spec §4.2)
# ---------------------------------------------------------------------------


def _ingest_audio_impl() -> tuple[dict, int]:
    """Shared logic for multipart or JSON body; returns (payload, http_status)."""
    from app.services.audio_pipeline import pipeline_available, run_pipeline_on_audio_bytes

    if not pipeline_available():
        return (
            {
                "error": "pipeline_unavailable",
                "message": (
                    "Install ML dependencies: pip install -r requirements.txt "
                    "(faster-whisper, transformers, soundfile, soxr, torch)."
                ),
            },
            503,
        )

    zone_id = request.form.get("zone_id") or request.args.get("zone_id")
    store_id = request.form.get("store_id") or "store-001"
    device_id = request.form.get("device_id") or "esp32-unknown"
    filename = "clip.wav"
    raw: bytes | None = None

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
        return (
            {
                "error": "missing_zone_id",
                "message": "Provide zone_id in form field or JSON (e.g. checkout-B-lane-4).",
            },
            400,
        )
    if raw is None:
        return (
            {
                "error": "missing_audio",
                "message": "Send multipart field 'audio' or JSON 'audio_b64'.",
            },
            400,
        )

    saved_name = save_uploaded_wav(raw, zone_id)

    try:
        result = run_pipeline_on_audio_bytes(
            raw,
            zone_id=zone_id,
            filename_hint=filename,
        )
    except ImportError as e:
        return ({"error": "import_error", "message": str(e)}, 503)
    except ValueError as e:
        return ({"error": "processing_error", "message": str(e)}, 400)
    except Exception as e:
        current_app.logger.exception("ingest pipeline failed")
        return ({"error": "pipeline_failed", "message": str(e)}, 500)

    row = mock_data.append_ingested_nlp(result.nlp_row)
    mock_data.touch_zone_after_ingest(zone_id, float(row["sentiment_score"]))
    mock_data.maybe_add_alert_from_ingest(
        zone_id,
        sentiment_score=float(row["sentiment_score"]),
        topics=list(row.get("topics") or []),
        transcript_snippet=result.transcript,
    )

    payload = {
        "ok": True,
        "store_id": store_id,
        "device_id": device_id,
        "zone_id": zone_id,
        "nlp": row,
        "transcript": result.transcript,
    }
    if saved_name:
        payload["recording_filename"] = saved_name
        payload["recording_url"] = f"/api/recordings/{saved_name}"

    return (payload, 200)


@bp.route("/recordings/<name>")
def serve_recording(name: str):
    """Play back a saved ingest WAV (basename only; must exist under data/recordings)."""
    path = resolve_safe_path(name)
    if path is None:
        return jsonify({"error": "not_found"}), 404
    return send_file(path, mimetype="audio/wav", as_attachment=False)


@bp.route("/ingest/audio", methods=["POST"])
def ingest_audio():
    """
    Accept audio from ESP32 or mock_esp32_client.py.

    - multipart/form-data: fields zone_id, store_id, device_id + file field `audio`
    - application/json: audio_b64, zone_id, ...
    """
    payload, status = _ingest_audio_impl()
    return jsonify(payload), status


@bp.route("/ingest/telemetry", methods=["POST"])
def ingest_telemetry():
    """Device heartbeat — updates zone last_seen (demo)."""
    if request.is_json:
        body = request.get_json(silent=True) or {}
        zone_id = body.get("zone_id")
    else:
        zone_id = request.form.get("zone_id")

    if not zone_id:
        return jsonify({"error": "missing_zone_id"}), 400

    mock_data.touch_zone_telemetry(zone_id)
    return jsonify({"ok": True, "zone_id": zone_id})
