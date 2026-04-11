#!/usr/bin/env python3
"""
Send a WAV (or any file) to the server over WebSocket — same ingest as ``mock_esp32_client.py``
but uses ``/api/ws/ingest`` with a JSON + base64 payload (good for ESP32 prototypes).

Usage::

  python run.py   # terminal 1

  python scripts/esp32_ws_ingest_file.py --file test_audio/03_payment_issue.wav

Requires: pip install websocket-client
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path
from urllib.parse import urlparse


def main() -> int:
    p = argparse.ArgumentParser(description="POST a file to /api/ws/ingest via WebSocket")
    p.add_argument("--file", "-f", type=Path, required=True, help="Audio file to send")
    p.add_argument("--base-url", default="http://127.0.0.1:5000", help="Flask origin")
    p.add_argument("--zone-id", default="checkout-B-lane-4")
    p.add_argument("--store-id", default="store-001")
    p.add_argument("--device-id", default="esp32-ws-file-test")
    args = p.parse_args()

    if not args.file.is_file():
        print(f"Not found: {args.file}", file=sys.stderr)
        return 2

    try:
        from websocket import create_connection
    except ImportError:
        print("pip install websocket-client", file=sys.stderr)
        return 1

    raw = args.file.read_bytes()
    parsed = urlparse(args.base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    netloc = parsed.netloc or "127.0.0.1:5000"
    ws_url = f"{scheme}://{netloc}/api/ws/ingest"

    payload = {
        "zone_id": args.zone_id,
        "store_id": args.store_id,
        "device_id": args.device_id,
        "filename": args.file.name,
        "audio_b64": base64.b64encode(raw).decode("ascii"),
    }

    try:
        ws = create_connection(ws_url, timeout=600)
        ws.send(json.dumps(payload))
        resp = ws.recv()
        ws.close()
    except OSError as e:
        print(f"{ws_url}: {e}", file=sys.stderr)
        return 1

    body = json.loads(resp if isinstance(resp, str) else resp.decode("utf-8"))
    status = int(body.pop("_status", 500))
    print(f"WS -> {status}")
    print(json.dumps(body, indent=2))
    return 0 if status == 200 and body.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
