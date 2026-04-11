"""
WebSocket ingest for ESP32 / devices that prefer WS over HTTP multipart.

Protocol (all messages UTF-8 JSON unless noted):

**Single-shot (small clips, same fields as HTTP JSON ingest)**

Send one text frame::

  {
    "zone_id": "checkout-B-lane-4",
    "store_id": "store-001",
    "device_id": "esp32-001",
    "filename": "clip.wav",
    "audio_b64": "<base64-encoded wav bytes>"
  }

Server replies with one text frame: same JSON shape as ``POST /api/ingest/audio``.

**Chunked binary (larger files, less base64 overhead)**

1. Text frame: ``{"type": "start", "zone_id": "...", "store_id": "...", "device_id": "...", "filename": "clip.wav"}``
2. One or more **binary** frames (raw bytes appended in order, e.g. WAV data).
3. Text frame: ``{"type": "end"}``

Server replies with one text frame containing the ingest result JSON.

Errors return ``{"ok": false, "error": "...", "message": "..."}`` with appropriate semantics.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from app.extensions import sock
from app.services.ingest_audio import process_ingest_audio_bytes


def _json_send(ws, payload: dict[str, Any], status: int) -> None:
    out = dict(payload)
    out["_status"] = status
    ws.send(json.dumps(out))


@sock.route("/api/ws/ingest")
def ws_ingest_audio(ws) -> None:
    """ESP32-friendly ingest over WebSocket."""
    buffer = bytearray()
    meta: dict[str, Any] = {}
    mode: str | None = None

    while True:
        msg = ws.receive()
        if msg is None:
            break

        if isinstance(msg, str):
            try:
                data = json.loads(msg)
            except json.JSONDecodeError:
                _json_send(
                    ws,
                    {"ok": False, "error": "invalid_json", "message": "Expected JSON text frames."},
                    400,
                )
                return

            # Single-shot: audio_b64 present
            b64 = data.get("audio_b64")
            if b64 is not None and data.get("type") != "start":
                try:
                    raw = base64.b64decode(b64)
                except Exception:
                    _json_send(ws, {"ok": False, "error": "invalid_base64"}, 400)
                    return
                zone_id = data.get("zone_id") or ""
                payload, status = process_ingest_audio_bytes(
                    raw,
                    zone_id=zone_id,
                    store_id=data.get("store_id") or "store-001",
                    device_id=data.get("device_id") or "esp32-ws",
                    filename=data.get("filename") or "clip.wav",
                )
                _json_send(ws, payload, status)
                return

            t = data.get("type")
            if t == "start":
                mode = "stream"
                meta = {
                    "zone_id": data.get("zone_id") or "",
                    "store_id": data.get("store_id") or "store-001",
                    "device_id": data.get("device_id") or "esp32-ws",
                    "filename": data.get("filename") or "clip.wav",
                }
                buffer.clear()
                continue
            if t == "end" and mode == "stream":
                raw = bytes(buffer)
                payload, status = process_ingest_audio_bytes(
                    raw,
                    zone_id=meta.get("zone_id") or "",
                    store_id=meta.get("store_id") or "store-001",
                    device_id=meta.get("device_id") or "esp32-ws",
                    filename=meta.get("filename") or "clip.wav",
                )
                _json_send(ws, payload, status)
                return

            _json_send(
                ws,
                {
                    "ok": False,
                    "error": "protocol_error",
                    "message": "Send JSON with audio_b64, or start binary stream with type:start then type:end.",
                },
                400,
            )
            return

        # Binary chunk (streaming)
        if mode != "stream":
            _json_send(
                ws,
                {
                    "ok": False,
                    "error": "protocol_error",
                    "message": "Binary frame before type:start.",
                },
                400,
            )
            return
        buffer.extend(msg)
