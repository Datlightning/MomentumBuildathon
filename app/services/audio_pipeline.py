"""
Local audio → transcript → sentiment + retail topics.

Uses faster-whisper (STT) and VADER (sentiment) so development stays free of cloud
APIs. Aligns with TECHNICAL_SPECIFICATION.md §3.3–3.4 “local fallback” path.

TODO: Optional Google STT + Natural Language when credentials are configured.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

import numpy as np

# ---------------------------------------------------------------------------
# Retail “why” topics (spec §4.4) — keyword scan, no API cost
# ---------------------------------------------------------------------------
_TOPIC_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("coupon", re.compile(r"\b(coupon|promo|discount\s+code)\b", re.I)),
    ("wait_time", re.compile(r"\b(wait|waiting|line|minutes?|forever)\b", re.I)),
    ("escalation", re.compile(r"\b(manager|supervisor|speak\s+to\s+someone|owner)\b", re.I)),
    ("payment", re.compile(r"\b(card|declined|reader|tap\s+to\s+pay|chip)\b", re.I)),
    ("price_match", re.compile(r"\b(price\s*match|website\s+price|ad\s+match)\b", re.I)),
    ("returns", re.compile(r"\b(return|refund|exchange|warranty)\b", re.I)),
]


def _classify_topics(text: str) -> list[str]:
    if not text or not text.strip():
        return []
    found: list[str] = []
    for name, pat in _TOP_PATTERNS:
        if pat.search(text):
            found.append(name)
    return found


def _vader_sentiment(text: str) -> dict[str, Any]:
    """Map VADER output to Google-style score (−1…1) + magnitude."""
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

    analyzer = SentimentIntensityAnalyzer()
    scores = analyzer.polarity_scores(text)
    compound = float(scores["compound"])
    # Magnitude: emotional intensity (approximate; NL API uses different math)
    magnitude = min(1.0, float(scores["neg"] + scores["pos"]) + abs(compound) * 0.5)
    label = "neutral"
    if compound <= -0.05:
        label = "negative"
    elif compound >= 0.05:
        label = "positive"

    # One sentence-level row for UI (split lightly for demo)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    sentence_sentiments: list[dict[str, Any]] = []
    for sent in sentences[:12]:
        s2 = analyzer.polarity_scores(sent)
        sentence_sentiments.append(
            {
                "text": sent,
                "score": float(s2["compound"]),
                "magnitude": min(1.0, float(s2["neg"] + s2["pos"]) + abs(s2["compound"]) * 0.5),
            }
        )
    if not sentence_sentiments and text.strip():
        sentence_sentiments.append(
            {
                "text": text.strip()[:500],
                "score": compound,
                "magnitude": magnitude,
            }
        )

    return {
        "sentiment_score": compound,
        "sentiment_magnitude": magnitude,
        "sentiment_label": label,
        "sentence_sentiments": sentence_sentiments,
    }


_whisper_model = None


def _get_whisper():
    """Lazy-load one model per process (heavy)."""
    global _whisper_model
    if _whisper_model is None:
        import os

        from faster_whisper import WhisperModel

        name = os.environ.get("WHISPER_MODEL", "base")
        device = os.environ.get("WHISPER_DEVICE", "cpu")
        ctype = os.environ.get("WHISPER_COMPUTE_TYPE", "int8")
        _whisper_model = WhisperModel(name, device=device, compute_type=ctype)
    return _whisper_model


def _load_audio_mono_16k(data: bytes) -> np.ndarray:
    """Decode WAV/FLAC/etc. bytes to mono float32 @ 16 kHz for Whisper."""
    import io

    import soundfile as sf
    import soxr

    buf = io.BytesIO(data)
    audio, sr = sf.read(buf, always_2d=False)
    if audio.ndim > 1:
        audio = np.mean(audio, axis=1)
    audio = np.asarray(audio, dtype=np.float32)
    if sr != 16000:
        audio = soxr.resample(audio, sr, 16000)
    return audio


def _ensure_mono_float32_16k(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """Resample / downmix to mono float32 @ 16 kHz (Whisper’s expected rate)."""
    import soxr

    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim > 1:
        audio = np.mean(audio, axis=1)
    audio = np.squeeze(audio)
    if sample_rate != 16000:
        audio = soxr.resample(audio, sample_rate, 16000)
    return audio.astype(np.float32)


@dataclass
class PipelineResult:
    transcript: str
    nlp_row: dict[str, Any]


def _run_pipeline_on_float32_16k_mono(
    audio_16k: np.ndarray,
    *,
    zone_id: str,
    source_hint: str,
) -> PipelineResult:
    """Shared path: Whisper STT → VADER sentiment → topic lexicon."""
    audio_16k = np.asarray(audio_16k, dtype=np.float32).squeeze()
    if audio_16k.size < 1600:
        raise ValueError(
            "Audio is shorter than ~0.1s at 16 kHz; record longer or check the input."
        )

    model = _get_whisper()
    segments, _info = model.transcribe(
        audio_16k,
        language="en",
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=400),
    )
    transcript = " ".join(segment.text.strip() for segment in segments).strip()
    if not transcript:
        raise ValueError("No speech detected (empty transcript). Try speaking louder or reducing background noise.")

    v = _vader_sentiment(transcript)
    topics = _classify_topics(transcript)

    nlp_row = {
        "id": f"ingest-{uuid.uuid4().hex[:12]}",
        "zone_id": zone_id,
        "created_at": "",  # filled by mock_data.append
        "transcript_redacted": transcript,
        "sentiment_score": v["sentiment_score"],
        "sentiment_magnitude": v["sentiment_magnitude"],
        "sentiment_label": v["sentiment_label"],
        "sentence_sentiments": v["sentence_sentiments"],
        "topics": topics,
        "backends": {"asr": "faster-whisper", "sentiment": "vader", "topics": "lexicon"},
        "source_file": source_hint,
    }
    return PipelineResult(transcript=transcript, nlp_row=nlp_row)


def run_pipeline_on_audio_bytes(
    audio_bytes: bytes,
    *,
    zone_id: str,
    filename_hint: str = "clip.wav",
) -> PipelineResult:
    """
    Transcribe with faster-whisper, then VADER + topic lexicon.

    Raises ImportError if optional deps missing; ValueError on empty/bad audio.
    """
    if not audio_bytes or len(audio_bytes) < 44:
        raise ValueError("Audio payload is empty or too small to be a valid clip.")

    audio = _load_audio_mono_16k(audio_bytes)
    return _run_pipeline_on_float32_16k_mono(
        audio, zone_id=zone_id, source_hint=filename_hint
    )


def run_pipeline_on_audio_array(
    audio: np.ndarray,
    sample_rate: int,
    *,
    zone_id: str,
    source_hint: str = "numpy",
) -> PipelineResult:
    """Run pipeline on in-memory audio (e.g. microphone buffer). `sample_rate` is the native rate."""
    audio_16k = _ensure_mono_float32_16k(audio, sample_rate)
    return _run_pipeline_on_float32_16k_mono(audio_16k, zone_id=zone_id, source_hint=source_hint)


# ---------------------------------------------------------------------------
# Laptop / headset microphone (sounddevice)
# ---------------------------------------------------------------------------


def list_input_devices() -> list[dict[str, Any]]:
    """Enumerate input-capable devices for debugging / CLI --list-devices."""
    try:
        import sounddevice as sd
    except ImportError as e:
        raise ImportError("Install sounddevice for microphone support: pip install sounddevice") from e

    out: list[dict[str, Any]] = []
    for i, d in enumerate(sd.query_devices()):
        if int(d.get("max_input_channels") or 0) > 0:
            out.append(
                {
                    "index": i,
                    "name": d.get("name", ""),
                    "default_samplerate": d.get("default_samplerate"),
                }
            )
    return out


def record_microphone_seconds(
    duration_seconds: float = 5.0,
    *,
    sample_rate: int | None = None,
    channels: int = 1,
    device: int | None = None,
) -> tuple[np.ndarray, int]:
    """
    Record from the default input device (or `device` index).

    Uses the device’s native sample rate when ``sample_rate`` is None (most
    reliable on Windows laptops). Audio is resampled to 16 kHz inside
    ``run_pipeline_on_audio_array`` / ``run_pipeline_from_microphone``.

    :param duration_seconds: How long to listen (e.g. 5–15 s for a test phrase).
    :param sample_rate: Force a rate (e.g. 16000); if None, use device default.
    :param device: ``sounddevice`` device index; None = OS default input.
    :returns: (mono float32 samples, sample_rate actually used)
    """
    try:
        import sounddevice as sd
    except ImportError as e:
        raise ImportError("Install sounddevice: pip install sounddevice") from e

    if device is not None:
        dev_id = device
    else:
        # ``default.device`` may be (input_id, output_id) or a single id (see sounddevice docs).
        ddef = sd.default.device
        dev_id = int(ddef[0] if isinstance(ddef, (tuple, list)) else ddef)
    if sample_rate is None:
        info = sd.query_devices(dev_id, "input")
        sample_rate = int(float(info["default_samplerate"]))

    frames = max(1, int(duration_seconds * sample_rate))
    block = sd.rec(
        frames,
        samplerate=sample_rate,
        channels=channels,
        dtype="float32",
        device=dev_id,
    )
    sd.wait()
    audio = np.asarray(block, dtype=np.float32)
    if audio.ndim > 1:
        audio = np.mean(audio, axis=1)
    return np.squeeze(audio), sample_rate


def run_pipeline_from_microphone(
    duration_seconds: float = 5.0,
    *,
    zone_id: str = "mic-local",
    sample_rate: int | None = None,
    device: int | None = None,
) -> PipelineResult:
    """
    Record from the laptop microphone, then run STT + sentiment.

    This is the main entry point for local “talk to the app” testing without
    an ESP32 or WAV file.

    Environment variables (optional):

    - ``MIC_DEVICE``: integer device index (overrides ``device`` when set).
    - ``MIC_SAMPLE_RATE``: force sample rate (some devices need 44100/48000).
    """
    import os

    env_dev = os.environ.get("MIC_DEVICE")
    if env_dev is not None and device is None:
        device = int(env_dev)
    env_sr = os.environ.get("MIC_SAMPLE_RATE")
    if env_sr is not None and sample_rate is None:
        sample_rate = int(env_sr)

    audio, sr = record_microphone_seconds(
        duration_seconds,
        sample_rate=sample_rate,
        channels=1,
        device=device,
    )
    return run_pipeline_on_audio_array(
        audio,
        sr,
        zone_id=zone_id,
        source_hint="microphone",
    )


def microphone_available() -> bool:
    """True if ``sounddevice`` can be imported (PortAudio bindings)."""
    try:
        import sounddevice  # noqa: F401

        return True
    except ImportError:
        return False


def pipeline_available() -> bool:
    """True if faster-whisper + file/decode deps import (file ingest + mic path)."""
    try:
        import faster_whisper  # noqa: F401
        import soundfile  # noqa: F401
        import soxr  # noqa: F401
        import vaderSentiment  # noqa: F401

        return True
    except ImportError:
        return False
