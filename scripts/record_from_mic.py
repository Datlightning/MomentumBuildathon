#!/usr/bin/env python3
"""
Record from the default laptop microphone and send audio to the Flask ingest API
(same path as ``mock_esp32_client.py``), so STT + sentiment run **inside the server**
and the dashboard updates.

Terminal 1: ``python run.py``

Terminal 2::

  python scripts/record_from_mic.py --seconds 6 --zone-id checkout-B-lane-4

List microphones::

  python scripts/record_from_mic.py --list-devices

Offline (no Flask): run pipeline in this process and print JSON only::

  python scripts/record_from_mic.py --seconds 5 --local-only

Environment (optional): ``MIC_DEVICE``, ``MIC_SAMPLE_RATE`` (see ``audio_pipeline``).
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))

    p = argparse.ArgumentParser(description="Record mic → POST /api/ingest/audio")
    p.add_argument("--seconds", type=float, default=5.0, help="Recording length in seconds.")
    p.add_argument("--zone-id", default="checkout-B-lane-4", help="Zone id for NLP row.")
    p.add_argument("--store-id", default="store-001", help="Store id (form field).")
    p.add_argument("--device-id", default="mic-local-script", help="Device id (form field).")
    p.add_argument("--device", type=int, default=None, help="Input device index (see --list-devices).")
    p.add_argument("--sample-rate", type=int, default=None, help="Force sample rate (default: device native).")
    p.add_argument(
        "--base-url",
        default="http://127.0.0.1:5000",
        help="Flask server (ingest runs here so the dashboard sees new rows).",
    )
    p.add_argument(
        "--local-only",
        action="store_true",
        help="Do not POST; run STT+sentiment in this process and print JSON (no dashboard).",
    )
    p.add_argument("--list-devices", action="store_true", help="Print input devices and exit.")
    args = p.parse_args()

    from app.services.audio_pipeline import (
        list_input_devices,
        microphone_available,
        pipeline_available,
        record_microphone_seconds,
        run_pipeline_from_microphone,
    )

    if args.list_devices:
        if not microphone_available():
            print("Install: pip install sounddevice", file=sys.stderr)
            return 1
        for d in list_input_devices():
            print(f"{d['index']:3}  {d['name']!s}  (default SR: {d.get('default_samplerate')})")
        return 0

    if not microphone_available():
        print("Missing sounddevice. Run: pip install sounddevice", file=sys.stderr)
        return 1

    print(f"Recording {args.seconds}s from microphone… speak now.", flush=True)

    if args.local_only:
        if not pipeline_available():
            print("Missing ML stack. Run: pip install -r requirements.txt", file=sys.stderr)
            return 1
        try:
            result = run_pipeline_from_microphone(
                duration_seconds=args.seconds,
                zone_id=args.zone_id,
                sample_rate=args.sample_rate,
                device=args.device,
            )
        except Exception as e:
            print(f"Pipeline error: {e}", file=sys.stderr)
            return 1
        print(json.dumps({"transcript": result.transcript, "nlp": result.nlp_row}, indent=2))
        return 0

    # Default: capture then POST WAV to Flask (same as mock ESP32).
    if not pipeline_available():
        print("Server needs ML deps for ingest. On the server: pip install -r requirements.txt", file=sys.stderr)
        return 1

    try:
        audio, sr = record_microphone_seconds(
            args.seconds,
            sample_rate=args.sample_rate,
            channels=1,
            device=args.device,
        )
    except Exception as e:
        print(f"Recording error: {e}", file=sys.stderr)
        return 1

    try:
        import numpy as np
        import soundfile as sf
    except ImportError:
        print("Install soundfile: pip install soundfile", file=sys.stderr)
        return 1

    buf = io.BytesIO()
    # float32 WAV is fine; ingest decodes via soundfile
    sf.write(buf, np.asarray(audio, dtype=np.float32), sr, format="WAV", subtype="FLOAT")
    wav_bytes = buf.getvalue()

    try:
        import requests
    except ImportError:
        print("Install requests: pip install requests", file=sys.stderr)
        return 1

    url = f"{args.base_url.rstrip('/')}/api/ingest/audio"
    try:
        r = requests.post(
            url,
            files={"audio": ("mic.wav", wav_bytes, "audio/wav")},
            data={
                "zone_id": args.zone_id,
                "store_id": args.store_id,
                "device_id": args.device_id,
            },
            timeout=600,
        )
    except OSError as e:
        print(f"Could not reach {url}: {e}", file=sys.stderr)
        print("Start the server: python run.py", file=sys.stderr)
        return 1

    print(f"POST {url} → {r.status_code}")
    try:
        print(json.dumps(r.json(), indent=2))
    except Exception:
        print(r.text)

    if r.ok:
        print("\nRefresh the dashboard to see the new NLP row.", flush=True)
    return 0 if r.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
