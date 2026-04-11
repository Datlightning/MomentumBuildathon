"""
Persist raw ingest audio for listen-back (dev / QA).

Files live under ``data/recordings/`` at project root. Disable with env
``SAVE_INGEST_AUDIO=0``.
"""

from __future__ import annotations

import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

# Project root: app/services -> app -> project
_ROOT = Path(__file__).resolve().parent.parent.parent
RECORDINGS_DIR = _ROOT / "data" / "recordings"

_SAFE_ZONE = re.compile(r"[^a-zA-Z0-9._-]+")


def _safe_zone(zone_id: str) -> str:
    z = _SAFE_ZONE.sub("_", zone_id.strip())[:80]
    return z or "zone"


def save_uploaded_wav(audio_bytes: bytes, zone_id: str) -> str | None:
    """
    Write bytes to disk; return filename only (no path) for use in URLs.

    Returns None if saving is disabled or write fails.
    """
    if os.environ.get("SAVE_INGEST_AUDIO", "1").lower() in ("0", "false", "no"):
        return None
    if not audio_bytes:
        return None

    try:
        RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    z = _safe_zone(zone_id)
    token = secrets.token_hex(4)
    name = f"{ts}_{z}_{token}.wav"
    path = RECORDINGS_DIR / name
    try:
        path.write_bytes(audio_bytes)
    except OSError:
        return None
    return name


def resolve_safe_path(filename: str) -> Path | None:
    """Return path if ``filename`` is a single basename under RECORDINGS_DIR."""
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    base = Path(filename).name
    if base != filename:
        return None
    if not base.endswith(".wav"):
        return None
    root = RECORDINGS_DIR.resolve()
    path = (RECORDINGS_DIR / base).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path if path.is_file() else None
