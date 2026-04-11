#!/usr/bin/env python3
"""
Probe microphone / line-in devices (PortAudio via sounddevice).

  # List inputs (* = OS default when --device is omitted)
  python scripts/test_mic_devices.py --list

  # Record 2s from one device and print RMS / peak (good for finding a working index)
  python scripts/test_mic_devices.py --device 5 --seconds 2

  # Record ~1.5s from every input device and print a level table (may take a minute)
  python scripts/test_mic_devices.py --scan

Requires: pip install sounddevice (see requirements.txt)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))

    p = argparse.ArgumentParser(description="List and test PortAudio input devices")
    p.add_argument(
        "--list",
        action="store_true",
        help="Print input devices and exit (default if no --scan / --device).",
    )
    p.add_argument(
        "--scan",
        action="store_true",
        help="Record a short clip from each input device and print RMS / peak.",
    )
    p.add_argument("--device", type=int, default=None, help="Test only this device index.")
    p.add_argument(
        "--seconds",
        type=float,
        default=1.5,
        help="Seconds per test recording (default: 1.5).",
    )
    args = p.parse_args()

    from app.services.audio_pipeline import (
        list_input_devices,
        microphone_available,
        mono_audio_levels,
        record_microphone_seconds,
        resolve_input_device_id,
    )

    if not microphone_available():
        print("Install sounddevice: pip install sounddevice", file=sys.stderr)
        return 1

    try:
        default_id = resolve_input_device_id(None)
    except Exception:
        default_id = None

    def print_list() -> None:
        print("Input devices (* = default used when scripts omit --device)\n")
        for d in list_input_devices():
            mark = " *" if default_id is not None and d["index"] == default_id else ""
            print(
                f"  {d['index']:3}{mark}  {d['name']!s}  (default SR: {d.get('default_samplerate')})"
            )

    if args.scan:
        all_devs = list_input_devices()
        if not all_devs:
            print("No input devices found.", file=sys.stderr)
            return 1
        print(
            f"Recording {args.seconds}s per device - speak at a normal volume when each line starts.\n",
            flush=True,
        )
        for d in all_devs:
            idx = d["index"]
            name = d.get("name", "?")
            print(f"[{idx}] {name}", flush=True)
            try:
                audio, sr = record_microphone_seconds(
                    args.seconds,
                    sample_rate=None,
                    channels=1,
                    device=idx,
                )
                lev = mono_audio_levels(audio)
                print(
                    f"     -> {len(audio) / sr:.2f}s @ {sr} Hz | "
                    f"RMS {lev['rms_dbfs']:.1f} dBFS | peak {lev['peak']:.5f}",
                    flush=True,
                )
            except Exception as e:
                print(f"     -> ERROR: {e}", flush=True)
            print(flush=True)
        print("Done. Pick a device index with strong peak (e.g. > 0.01) for --device.")
        return 0

    if args.device is not None:
        print(f"Recording {args.seconds}s from device {args.device} — speak now.\n", flush=True)
        try:
            audio, sr = record_microphone_seconds(
                args.seconds,
                sample_rate=None,
                channels=1,
                device=args.device,
            )
        except Exception as e:
            print(f"Recording failed: {e}", file=sys.stderr)
            return 1
        lev = mono_audio_levels(audio)
        print(f"Duration: {len(audio) / sr:.2f}s @ {sr} Hz")
        print(f"RMS: {lev['rms_dbfs']:.1f} dBFS")
        print(f"Peak: {lev['peak']:.6f}")
        if lev["peak"] < 0.001:
            print(
                "\nVery quiet or silent - try another --device or check Windows mic privacy / default input.",
                file=sys.stderr,
            )
            return 2
        return 0

    if not args.list and not args.scan and args.device is None:
        args.list = True

    if args.list:
        print_list()
        print(
            "\nExamples:\n"
            "  python scripts/test_mic_devices.py --device 5 --seconds 2\n"
            "  python scripts/test_mic_devices.py --scan\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
