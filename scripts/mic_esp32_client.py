#!/usr/bin/env python3
"""
Microphone → ingest on the Flask app (same contract as ``mock_esp32_client.py``).

This is a thin entry point over ``record_from_mic.py``.

**HTTP (default):** ``POST /api/ingest/audio`` multipart.

**WebSocket (ESP32-friendly):** ``--ws`` sends JSON with ``audio_b64`` to ``ws://<host>/api/ws/ingest``.

Examples (Flask running: ``python run.py``)::

  python scripts/mic_esp32_client.py --seconds 8
  python scripts/mic_esp32_client.py --ws --seconds 8
  python scripts/mic_esp32_client.py --seconds 5 --zone-id service-desk-1 --base-url http://127.0.0.1:5000

List input devices::

  python scripts/mic_esp32_client.py --list-devices
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    spec = importlib.util.spec_from_file_location("_record_from_mic", here / "record_from_mic.py")
    if spec is None or spec.loader is None:
        print("Could not load record_from_mic.py", file=sys.stderr)
        return 1
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return int(mod.main())


if __name__ == "__main__":
    raise SystemExit(main())
