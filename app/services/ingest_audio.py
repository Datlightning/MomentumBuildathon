"""
Shared audio ingest: bytes -> STT + NLP + mock_data updates.

Used by HTTP ``/api/ingest/audio`` and the WebSocket ingest endpoint.
"""

from __future__ import annotations

import logging

from flask import current_app

from app.services import mock_data
from app.services.recordings_store import save_uploaded_wav


def process_ingest_audio_bytes(
    raw: bytes,
    *,
    zone_id: str,
    store_id: str = "store-001",
    device_id: str = "esp32-unknown",
    filename: str = "clip.wav",
) -> tuple[dict, int]:
    """
    Run the full ingest pipeline on raw audio bytes (WAV/FLAC/etc. per soundfile).

    Returns ``(payload_dict, http_status)``. On success, ``payload_dict`` includes
    ``ok``, ``nlp``, ``transcript``, etc.
    """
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

    if not zone_id or not str(zone_id).strip():
        return (
            {
                "error": "missing_zone_id",
                "message": "Provide zone_id (e.g. checkout-B-lane-4).",
            },
            400,
        )
    if not raw:
        return (
            {
                "error": "missing_audio",
                "message": "Audio payload is empty.",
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
        try:
            current_app.logger.exception("ingest pipeline failed")
        except RuntimeError:
            logging.exception("ingest pipeline failed")
        return ({"error": "pipeline_failed", "message": str(e)}, 500)

    row = mock_data.append_ingested_nlp(result.nlp_row)
    mock_data.touch_zone_after_ingest(zone_id, float(row["sentiment_score"]))
    mock_data.maybe_add_alert_from_ingest(
        zone_id,
        sentiment_score=float(row["sentiment_score"]),
        topics=list(row.get("topics") or []),
        transcript_snippet=result.transcript,
    )

    payload: dict = {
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
