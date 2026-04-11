#!/usr/bin/env python3
"""
ESP32-style **CLI client** (no browser): record the default microphone, POST multipart
audio to ``/api/ingest/audio`` — same wire format as ``mock_esp32_client.py``.
STT + sentiment run on the **Flask server**; you only need ``sounddevice`` + ``requests``
here (full ML stack stays on the server).

Terminal 1: ``python run.py``

Terminal 2 (HTTP)::

  python scripts/record_from_mic.py --seconds 6 --zone-id checkout-B-lane-4

Same over **WebSocket** (``ws://.../api/ws/ingest``)::

  python scripts/record_from_mic.py --ws --seconds 6 --zone-id checkout-B-lane-4

Same idea, clearer name::

  python scripts/mic_esp32_client.py --seconds 6
  python scripts/mic_esp32_client.py --ws --seconds 6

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

    p = argparse.ArgumentParser(description="Record mic -> POST /api/ingest/audio")
    p.add_argument("--seconds", type=float, default=5.0, help="Recording length in seconds.")
    p.add_argument("--zone-id", default="checkout-B-lane-4", help="Zone id for NLP row.")
    p.add_argument("--store-id", default="store-001", help="Store id (form field).")
    p.add_argument(
        "--device-id",
        default="esp32-mock-001",
        help="Device id (form field; same default as mock_esp32_client.py).",
    )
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
    p.add_argument(
        "--websocket",
        "--ws",
        action="store_true",
        help="Send ingest over WebSocket (ws://host/api/ws/ingest) instead of HTTP POST.",
    )
    args = p.parse_args()

    from app.services.audio_pipeline import (
        input_device_summary,
        list_input_devices,
        microphone_available,
        mono_audio_levels,
        pipeline_available,
        record_microphone_seconds,
        resolve_input_device_id,
        run_pipeline_from_microphone,
    )

    if args.list_devices:
        if not microphone_available():
            print("Install: pip install sounddevice", file=sys.stderr)
            return 1
        try:
            default_in = resolve_input_device_id(None)
        except Exception:
            default_in = None
        print("Index  Device name  (default SR)  [*] = default input used when --device is omitted\n")
        for d in list_input_devices():
            mark = " *" if default_in is not None and d["index"] == default_in else ""
            print(
                f"{d['index']:3}{mark}  {d['name']!s}  (default SR: {d.get('default_samplerate')})"
            )
        return 0

    if not microphone_available():
        print("Missing sounddevice. Run: pip install sounddevice", file=sys.stderr)
        return 1

    try:
        summ = input_device_summary(args.device)
    except Exception as e:
        print(f"Could not open input device: {e}", file=sys.stderr)
        print("List devices: python scripts/mic_esp32_client.py --list-devices", file=sys.stderr)
        return 1

    print(f"Using input device [{summ['id']}]: {summ['name']}", flush=True)
    if args.sample_rate is not None:
        print(f"Sample rate: {args.sample_rate} Hz (--sample-rate)", flush=True)
    else:
        print(f"Sample rate: {int(summ['default_samplerate'])} Hz (device default; override with --sample-rate)", flush=True)

    print(f"Recording {args.seconds}s from microphone - speak now.", flush=True)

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

    # Default: capture then POST WAV to Flask (same as mock ESP32). ML runs on server only.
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

    lev = mono_audio_levels(audio)
    print(
        f"Captured {len(audio) / sr:.2f}s @ {sr} Hz | level RMS {lev['rms_dbfs']:.1f} dBFS, peak {lev['peak']:.4f}",
        flush=True,
    )
    if lev["rms_dbfs"] < -45.0 or lev["peak"] < 0.002:
        print(
            "Warning: clip looks very quiet - Windows may be using the wrong mic, input is muted, "
            "or Settings > Privacy > Microphone is off. List devices and pick one: "
            "--list-devices  then  --device N",
            file=sys.stderr,
        )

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

    body: dict | None = None
    ok = False

    if args.websocket:
        try:
            import base64 as b64mod
            from urllib.parse import urlparse

            from websocket import create_connection
        except ImportError:
            print("WebSocket ingest requires: pip install websocket-client", file=sys.stderr)
            return 1
        parsed = urlparse(args.base_url)
        scheme = "wss" if parsed.scheme == "https" else "ws"
        netloc = parsed.netloc or "127.0.0.1:5000"
        ws_url = f"{scheme}://{netloc}/api/ws/ingest"
        print(f"WebSocket {ws_url} ({len(wav_bytes)} bytes)…", flush=True)
        try:
            ws = create_connection(ws_url, timeout=600)
            ws.send(
                json.dumps(
                    {
                        "zone_id": args.zone_id,
                        "store_id": args.store_id,
                        "device_id": args.device_id,
                        "filename": "mic.wav",
                        "audio_b64": b64mod.b64encode(wav_bytes).decode("ascii"),
                    }
                )
            )
            resp = ws.recv()
            ws.close()
        except OSError as e:
            print(f"Could not reach {ws_url}: {e}", file=sys.stderr)
            print("Start the server: python run.py", file=sys.stderr)
            return 1
        try:
            body = json.loads(resp) if isinstance(resp, str) else json.loads(resp.decode("utf-8"))
        except Exception:
            print(resp, file=sys.stderr)
            return 1
        status = int(body.pop("_status", 500))
        ok = status == 200 and body.get("ok") is True
        print(f"WS → {status}")
        print(json.dumps(body, indent=2))
        if body.get("error") == "processing_error":
            print(
                "\nIf the clip had speech but Whisper returned empty: try a different mic (--device), "
                "speak closer, or reduce fan noise. Restart Flask after pipeline code changes.",
                file=sys.stderr,
            )
    else:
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
            body = r.json()
            print(json.dumps(body, indent=2))
        except Exception:
            print(r.text)
            body = None
        ok = bool(r.ok)
        if body and body.get("error") == "processing_error":
            print(
                "\nIf the clip had speech but Whisper returned empty: try a different mic (--device), "
                "speak closer, or reduce fan noise. Restart Flask after pipeline code changes.",
                file=sys.stderr,
            )

    if ok:
        try:
            import requests
        except ImportError:
            requests = None  # type: ignore[assignment]
        if requests is not None:
            tele_url = f"{args.base_url.rstrip('/')}/api/ingest/telemetry"
            try:
                tr = requests.post(
                    tele_url,
                    json={
                        "device_id": args.device_id,
                        "store_id": args.store_id,
                        "zone_id": args.zone_id,
                        "telemetry": {"mic_script": True},
                    },
                    timeout=10,
                )
                print(f"POST {tele_url} → {tr.status_code}", flush=True)
            except OSError as e:
                print(f"(telemetry optional) {e}", file=sys.stderr)
        print("\nRefresh the dashboard to see the new NLP row.", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
