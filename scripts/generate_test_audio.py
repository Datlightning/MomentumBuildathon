#!/usr/bin/env python3
"""
Build labeled WAV clips with Windows SAPI (pyttsx3) for pipeline testing.

Run from repo root::

  pip install pyttsx3
  python scripts/generate_test_audio.py
  python scripts/generate_test_audio.py --angry-only

Output::

  test_audio/*.wav           — mixed retail scenarios
  test_audio/angry/*.wav    — strongly negative / irate phrasing (language only;
                             TTS still sounds “flat,” but STT + sentiment see angry text)

Use with::

  python scripts/test_audio_analysis.py --file test_audio/angry/02_furious_refund.wav
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# (filename_stem, spoken text)
SCENARIOS: list[tuple[str, str]] = [
    (
        "01_negative_checkout",
        "I am frustrated waiting in line. I need a manager now.",
    ),
    (
        "02_coupon_complaint",
        "This coupon is not applying at the register. I already waited twenty minutes.",
    ),
    (
        "03_payment_issue",
        "My card keeps declining on your reader. Can you try again?",
    ),
    (
        "04_positive_short",
        "Thank you, the checkout was quick and the cashier was helpful.",
    ),
    (
        "05_price_match",
        "I need a price match for this item from your website.",
    ),
]

# Profanity-free but high-arousal / hostile retail language (for sentiment + keyword testing).
ANGRY_SCENARIOS: list[tuple[str, str]] = [
    (
        "01_irate_manager",
        "I am furious! This is completely unacceptable! Get me your manager right now!",
    ),
    (
        "02_furious_refund",
        "I want my money back immediately! You charged me twice and nobody will help!",
    ),
    (
        "03_waiting_rage",
        "I have been standing in this line for forty minutes! This is ridiculous! I demand to speak to someone in charge!",
    ),
    (
        "04_never_again",
        "This is the worst service I have ever seen! I am never shopping here again!",
    ),
    (
        "05_false_advertising",
        "You lied about the sale price! I am done being ignored! I want a supervisor on the floor now!",
    ),
    (
        "06_broken_promise",
        "You promised this would be fixed yesterday! I am sick of your excuses! Fix it or give me a full refund!",
    ),
]


def _write_all(
    engine: object,
    root: Path,
    pairs: list[tuple[str, str]],
    subdir: str | None,
) -> None:
    out_dir = root / "test_audio" / subdir if subdir else root / "test_audio"
    out_dir.mkdir(parents=True, exist_ok=True)
    for stem, text in pairs:
        path = out_dir / f"{stem}.wav"
        engine.save_to_file(text, str(path.resolve()))
        engine.runAndWait()
        size = path.stat().st_size
        rel = path.relative_to(root)
        print(f"Wrote {rel} ({size} bytes)")


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    p = argparse.ArgumentParser(description="Generate TTS WAV clips for Mometum tests.")
    p.add_argument(
        "--angry-only",
        action="store_true",
        help="Only write test_audio/angry/*.wav (irate phrasing).",
    )
    p.add_argument(
        "--skip-base",
        action="store_true",
        help="Skip test_audio/*.wav and only generate angry set (same as --angry-only).",
    )
    args = p.parse_args()
    angry_only = args.angry_only or args.skip_base

    try:
        import pyttsx3
    except ImportError:
        print("Install: pip install pyttsx3", file=sys.stderr)
        return 1

    engine = pyttsx3.init()
    if not angry_only:
        _write_all(engine, root, SCENARIOS, subdir=None)
    _write_all(engine, root, ANGRY_SCENARIOS, subdir="angry")

    print("\nExamples:")
    print("  python scripts/test_audio_analysis.py --file test_audio/angry/01_irate_manager.wav")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
