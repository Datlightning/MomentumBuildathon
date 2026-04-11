#!/usr/bin/env python3
"""
Test **only** the audio analysis stack: faster-whisper (STT) → transformer sentiment
(default) or VADER if ``SENTIMENT_BACKEND=vader`` → retail keyword topics.
No Flask server and no mock_data.

Prerequisites::

  pip install -r requirements.txt

Examples::

  python scripts/test_audio_analysis.py --file samples/test.wav
  python scripts/test_audio_analysis.py --mic --seconds 6
  python scripts/test_audio_analysis.py --mic --seconds 4 --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))

    p = argparse.ArgumentParser(
        description="Run STT + sentiment + topics (audio_pipeline only).",
    )
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--file",
        "-f",
        type=Path,
        help="Path to WAV/FLAC/etc. (anything soundfile can read).",
    )
    src.add_argument(
        "--mic",
        action="store_true",
        help="Record from the default microphone for --seconds.",
    )
    p.add_argument(
        "--seconds",
        type=float,
        default=5.0,
        help="With --mic: recording length (default: 5).",
    )
    p.add_argument(
        "--device",
        type=int,
        default=None,
        help="With --mic: input device index (see --list-devices).",
    )
    p.add_argument(
        "--sample-rate",
        type=int,
        default=None,
        help="With --mic: force sample rate (default: device native).",
    )
    p.add_argument(
        "--list-devices",
        action="store_true",
        help="List input devices and exit.",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="Print one JSON object instead of a text report.",
    )
    args = p.parse_args()

    from app.services import audio_pipeline as ap

    if args.list_devices:
        if not ap.microphone_available():
            print("Install sounddevice: pip install sounddevice", file=sys.stderr)
            return 1
        for d in ap.list_input_devices():
            print(f"{d['index']:3}  {d['name']!s}  (SR: {d.get('default_samplerate')})")
        return 0

    if not ap.pipeline_available():
        print(
            "ML dependencies missing. Install: pip install -r requirements.txt\n"
            "(faster-whisper, transformers, soundfile, soxr, torch, sounddevice for --mic)",
            file=sys.stderr,
        )
        return 1

    zone_id = "test-zone"

    try:
        if args.file is not None:
            if not args.file.is_file():
                print(f"Not found: {args.file}", file=sys.stderr)
                return 2
            raw = args.file.read_bytes()
            result = ap.run_pipeline_on_audio_bytes(
                raw,
                zone_id=zone_id,
                filename_hint=args.file.name,
            )
        else:
            if not ap.microphone_available():
                print("Install sounddevice: pip install sounddevice", file=sys.stderr)
                return 1
            print(f"Recording {args.seconds}s… speak now.\n", flush=True)
            result = ap.run_pipeline_from_microphone(
                duration_seconds=args.seconds,
                zone_id=zone_id,
                sample_rate=args.sample_rate,
                device=args.device,
            )
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    row = result.nlp_row
    payload = {
        "transcript": result.transcript,
        "sentiment_score": row["sentiment_score"],
        "sentiment_magnitude": row["sentiment_magnitude"],
        "sentiment_label": row["sentiment_label"],
        "topics": row["topics"],
        "sentence_sentiments": row.get("sentence_sentiments"),
        "backends": row.get("backends"),
    }

    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print("--- Audio analysis (pipeline only) ---\n")
    print(f"Transcript:\n  {result.transcript}\n")
    print(
        f"Sentiment:  {row['sentiment_label']}  "
        f"(score {row['sentiment_score']:.3f}, magnitude {row['sentiment_magnitude']:.3f})\n"
    )
    print(f"Topics:     {', '.join(row['topics']) if row['topics'] else '(none matched)'}\n")
    print(f"Backends:   {row.get('backends')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
