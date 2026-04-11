#!/usr/bin/env python3
"""
Mock ESP32 client — sends audio to the Flask ingest API over HTTP.

Real ESP32 firmware would do the same: WiFi HTTPClient POST multipart or JSON
with base64 audio (TECHNICAL_SPECIFICATION.md §3.7, §4.1).

Usage (from repo root, Flask running: python run.py):

  python scripts/mock_esp32_client.py --file path/to/sample.wav
  python scripts/mock_esp32_client.py --file clip.wav --zone-id checkout-B-lane-4 --base-url http://127.0.0.1:5000

Dependencies: pip install requests
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser(description="POST a WAV/audio file like a remote ESP32 module.")
    p.add_argument(
        "--file",
        "-f",
        type=Path,
        required=True,
        help="Path to audio file (WAV/FLAC/OGG supported by soundfile on server).",
    )
    p.add_argument(
        "--base-url",
        default="http://127.0.0.1:5000",
        help="Flask server origin (no trailing slash).",
    )
    p.add_argument(
        "--zone-id",
        default="checkout-B-lane-4",
        help="Logical lane/zone id (must match dashboard zones).",
    )
    p.add_argument(
        "--store-id",
        default="store-001",
        help="Store identifier.",
    )
    p.add_argument(
        "--device-id",
        default="esp32-mock-001",
        help="Simulated ESP32 device id.",
    )
    p.add_argument(
        "--json-body",
        action="store_true",
        help="Send JSON with base64 audio instead of multipart (tests alternate wire format).",
    )
    args = p.parse_args()

    if not args.file.is_file():
        print(f"File not found: {args.file}", file=sys.stderr)
        return 2

    try:
        import requests
    except ImportError:
        print("Install requests: pip install requests", file=sys.stderr)
        return 1

    ingest_url = f"{args.base_url.rstrip('/')}/api/ingest/audio"
    tele_url = f"{args.base_url.rstrip('/')}/api/ingest/telemetry"

    raw = args.file.read_bytes()

    if args.json_body:
        import base64

        payload = {
            "device_id": args.device_id,
            "store_id": args.store_id,
            "zone_id": args.zone_id,
            "audio_encoding": "inline_file",
            "sample_rate": 16000,
            "audio_b64": base64.b64encode(raw).decode("ascii"),
            "filename": args.file.name,
        }
        r = requests.post(ingest_url, json=payload, timeout=600)
    else:
        # Same as typical ESP32 → edge gateway: multipart form
        r = requests.post(
            ingest_url,
            files={"audio": (args.file.name, raw, "application/octet-stream")},
            data={
                "zone_id": args.zone_id,
                "store_id": args.store_id,
                "device_id": args.device_id,
            },
            timeout=600,
        )

    print(f"POST {ingest_url} → {r.status_code}")
    try:
        print(json.dumps(r.json(), indent=2))
    except Exception:
        print(r.text)

    # Optional heartbeat (does not block success of ingest)
    try:
        tr = requests.post(
            tele_url,
            json={
                "device_id": args.device_id,
                "store_id": args.store_id,
                "zone_id": args.zone_id,
                "telemetry": {"mock_client": True},
            },
            timeout=10,
        )
        print(f"POST {tele_url} → {tr.status_code}")
    except OSError as e:
        print(f"(telemetry optional) {e}", file=sys.stderr)

    return 0 if r.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
