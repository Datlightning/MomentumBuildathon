"""
Local audio → transcript → sentiment + retail topics.

Uses faster-whisper (STT) and, by default, a **3-class RoBERTa** sentiment model
(``cardiffnlp/twitter-roberta-base-sentiment-latest``) — much stronger than VADER on
neutral / transactional phrases (price match, payment issues). Set
``SENTIMENT_BACKEND=vader`` to force the legacy lexicon. Aligns with
TECHNICAL_SPECIFICATION.md §3.3–3.4.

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
    for name, pat in _TOPIC_PATTERNS:
        if pat.search(text):
            found.append(name)
    return found


_sentiment_pipe = None


def _get_sentiment_pipe():
    """Lazy-load Hugging Face sentiment classifier (CPU/GPU via env)."""
    global _sentiment_pipe
    if _sentiment_pipe is None:
        import os

        import torch
        from transformers import pipeline

        model_name = os.environ.get(
            "SENTIMENT_TRANSFORMER_MODEL",
            "cardiffnlp/twitter-roberta-base-sentiment-latest",
        )
        dev = os.environ.get("TRANSFORMERS_DEVICE")
        if dev is not None:
            device = int(dev)
        else:
            device = 0 if torch.cuda.is_available() else -1
        _sentiment_pipe = pipeline(
            "sentiment-analysis",
            model=model_name,
            device=device,
        )
    return _sentiment_pipe


def _transformer_sentiment(text: str) -> dict[str, Any]:
    """
    Transformer sentiment (default): 3-class RoBERTa handles neutral / transactional
    retail language much better than VADER (e.g. price match, card declined).
    """
    pipe = _get_sentiment_pipe()
    t = text.strip()
    if not t:
        return {
            "sentiment_score": 0.0,
            "sentiment_magnitude": 0.0,
            "sentiment_label": "neutral",
            "sentence_sentiments": [],
        }

    n_lab = int(getattr(pipe.model.config, "num_labels", 3))
    raw = pipe(t, truncation=True, max_length=512, top_k=n_lab)
    if not isinstance(raw, list):
        raw = [raw]

    by_l = {str(x["label"]).lower(): float(x["score"]) for x in raw}
    p_neg = by_l.get("negative", by_l.get("neg", 0.0))
    p_neu = by_l.get("neutral", by_l.get("neu", 0.0))
    p_pos = by_l.get("positive", by_l.get("pos", 0.0))

    # Binary SST-style models (no neutral logit)
    if p_neu == 0.0 and "neutral" not in by_l and "neu" not in by_l:
        p_neg = by_l.get("negative", by_l.get("label_0", list(by_l.values())[0] if len(by_l) == 2 else 0.0))
        p_pos = by_l.get("positive", by_l.get("label_1", list(by_l.values())[-1] if len(by_l) == 2 else 0.0))
        if p_neg == 0 and p_pos == 0 and len(by_l) == 2:
            ks = list(by_l.keys())
            p_neg, p_pos = by_l[ks[0]], by_l[ks[1]]

    total = p_neg + p_neu + p_pos
    if total > 0:
        p_neg, p_neu, p_pos = p_neg / total, p_neu / total, p_pos / total

    # −1…+1: negative vs positive pull; neutral sits in the middle when p_neu high
    sentiment_score = float(p_pos - p_neg)
    # How "non-flat" the utterance is (1 = clearly negative or positive, 0 = neutral)
    sentiment_magnitude = float(min(1.0, max(0.0, 1.0 - p_neu)))

    if p_neg >= p_neu and p_neg >= p_pos:
        sentiment_label = "negative"
    elif p_pos >= p_neu and p_pos >= p_neg:
        sentiment_label = "positive"
    else:
        sentiment_label = "neutral"

    # Per-sentence (same model; truncated for speed)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", t) if s.strip()]
    sentence_sentiments: list[dict[str, Any]] = []
    for sent in sentences[:10]:
        sr = pipe(sent, truncation=True, max_length=256, top_k=n_lab)
        if not isinstance(sr, list):
            sr = [sr]
        bl = {str(x["label"]).lower(): float(x["score"]) for x in sr}
        pn = bl.get("negative", bl.get("neg", 0.0))
        pz = bl.get("neutral", bl.get("neu", 0.0))
        pp = bl.get("positive", bl.get("pos", 0.0))
        if pz == 0 and "neutral" not in bl:
            pn = next((v for k, v in bl.items() if "neg" in k), pn)
            pp = next((v for k, v in bl.items() if "pos" in k and "neg" not in k), pp)
        tot = pn + pz + pp
        if tot > 0:
            pn, pz, pp = pn / tot, pz / tot, pp / tot
        sc = float(pp - pn)
        mag = float(min(1.0, max(0.0, 1.0 - pz)))
        sentence_sentiments.append({"text": sent, "score": sc, "magnitude": mag})

    if not sentence_sentiments:
        sentence_sentiments.append(
            {
                "text": t[:500],
                "score": sentiment_score,
                "magnitude": sentiment_magnitude,
            }
        )

    return {
        "sentiment_score": sentiment_score,
        "sentiment_magnitude": sentiment_magnitude,
        "sentiment_label": sentiment_label,
        "sentence_sentiments": sentence_sentiments,
    }


def _vader_sentiment(text: str) -> dict[str, Any]:
    """Map VADER output to Google-style score (−1…1) + magnitude (legacy fallback)."""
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


def _analyze_sentiment(text: str) -> tuple[dict[str, Any], str]:
    """
    Default: Hugging Face transformers (3-class RoBERTa).
    Set ``SENTIMENT_BACKEND=vader`` to force VADER.

    If transformers fails at runtime, falls back to VADER when available.
    """
    import os

    mode = os.environ.get("SENTIMENT_BACKEND", "transformers").lower().strip()
    if mode == "vader":
        return _vader_sentiment(text), "vader"
    try:
        return _transformer_sentiment(text), "transformers"
    except Exception:
        return _vader_sentiment(text), "vader"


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
    """Shared path: Whisper STT → transformer (or VADER) sentiment → topic lexicon."""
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
        segments, _info = model.transcribe(
            audio_16k,
            language="en",
            vad_filter=False,
        )
        transcript = " ".join(segment.text.strip() for segment in segments).strip()
    if not transcript:
        raise ValueError("No speech detected (empty transcript). Try speaking louder or reducing background noise.")
    v, sent_backend = _analyze_sentiment(transcript)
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
        "backends": {"asr": "faster-whisper", "sentiment": sent_backend, "topics": "lexicon"},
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


def resolve_input_device_id(device: int | None) -> int:
    """PortAudio input index to use (``None`` = OS default input)."""
    try:
        import sounddevice as sd
    except ImportError as e:
        raise ImportError("Install sounddevice: pip install sounddevice") from e
    if device is not None:
        return int(device)
    ddef = sd.default.device
    if isinstance(ddef, (tuple, list)):
        return int(ddef[0])
    if hasattr(ddef, "__getitem__"):
        return int(ddef[0])
    return int(ddef)


def input_device_summary(device: int | None) -> dict[str, Any]:
    """Id + name + default rate for the input that will be used (for CLI / debugging)."""
    import sounddevice as sd

    dev_id = resolve_input_device_id(device)
    info = sd.query_devices(dev_id, "input")
    return {
        "id": dev_id,
        "name": str(info.get("name", "")),
        "default_samplerate": float(info.get("default_samplerate") or 0),
        "max_input_channels": int(info.get("max_input_channels") or 0),
    }


def mono_audio_levels(audio: np.ndarray) -> dict[str, float]:
    """RMS / peak for float32 mono samples in roughly −1…1 (typical mic float)."""
    a = np.asarray(audio, dtype=np.float64).ravel()
    if a.size == 0:
        return {"rms": 0.0, "peak": 0.0, "rms_dbfs": -120.0}
    rms = float(np.sqrt(np.mean(a * a)))
    peak = float(np.max(np.abs(a)))
    rms_dbfs = 20.0 * float(np.log10(max(rms, 1e-12)))
    return {"rms": rms, "peak": peak, "rms_dbfs": rms_dbfs}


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

    dev_id = resolve_input_device_id(device)
    info = sd.query_devices(dev_id, "input")
    if sample_rate is None:
        sample_rate = int(float(info["default_samplerate"]))
    max_in = int(info.get("max_input_channels") or 1)
    # Windows/Intel: ``channels=1`` often binds only the first PortAudio channel, which can be
    # silent while the mic is on channel 2. Record stereo when available and downmix to mono.
    rec_channels = channels
    if channels == 1 and max_in >= 2:
        rec_channels = min(2, max_in)

    frames = max(1, int(duration_seconds * sample_rate))
    # ``latency='high'`` helps some Windows drivers (Intel SST / WASAPI) return non-empty buffers.
    block = sd.rec(
        frames,
        samplerate=sample_rate,
        channels=rec_channels,
        dtype="float32",
        device=dev_id,
        latency="high",
    )
    sd.wait()
    audio = np.asarray(block, dtype=np.float32)
    if audio.ndim > 1:
        means = np.mean(audio, axis=1)
        # If downmix is silent but one channel has signal (driver quirk), keep the louder channel.
        peak_m = float(np.max(np.abs(means))) if means.size else 0.0
        if peak_m < 1e-10:
            peaks = [float(np.max(np.abs(audio[:, c]))) for c in range(audio.shape[1])]
            best = int(np.argmax(peaks))
            if peaks[best] >= 1e-10:
                audio = audio[:, best]
            else:
                audio = means
        else:
            audio = means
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
    """True if STT + deps import; sentiment needs either ``transformers`` or ``vaderSentiment``."""
    try:
        import faster_whisper  # noqa: F401
        import soundfile  # noqa: F401
        import soxr  # noqa: F401
    except ImportError:
        return False
    try:
        import transformers  # noqa: F401
        import torch  # noqa: F401

        return True
    except ImportError:
        pass
    try:
        import vaderSentiment  # noqa: F401

        return True
    except ImportError:
        return False
