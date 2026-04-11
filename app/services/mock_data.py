"""
Mock domain data for UI development.

TODO (backend): Replace reads with SQLAlchemy queries against:
  - devices, nlp_results, alerts (see TECHNICAL_SPECIFICATION.md §5)

Shape aligns with spec §4.4–4.5 (transcript, sentiment score/magnitude, topics,
severity, fusion alerts). Values are realistic demo content only.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Zones (ESP32 / checkout lane context — spec §3.7, §4.1)
# ---------------------------------------------------------------------------
MOCK_ZONES: list[dict[str, Any]] = [
    {
        "id": "checkout-B-lane-4",
        "label": "Checkout B · Lane 4",
        "store_id": "store-001",
        "device_id": "esp32-lane-4",
        "last_seen_ms": int(_utc_now().timestamp() * 1000),
        # Rolling tension 0–100 from fusion (spec §4.5); mock only
        "tension_score": 72,
        "status": "attention",
    },
    {
        "id": "checkout-B-lane-2",
        "label": "Checkout B · Lane 2",
        "store_id": "store-001",
        "device_id": "esp32-lane-2",
        "last_seen_ms": int(_utc_now().timestamp() * 1000) - 120_000,
        "tension_score": 24,
        "status": "ok",
    },
    {
        "id": "service-desk-1",
        "label": "Service Desk 1",
        "store_id": "store-001",
        "device_id": "esp32-service-1",
        "last_seen_ms": int(_utc_now().timestamp() * 1000) - 30_000,
        "tension_score": 41,
        "status": "ok",
    },
]


# ---------------------------------------------------------------------------
# NLP results (spec §4.4 output record)
# ---------------------------------------------------------------------------
def _demo_nlp_results() -> list[dict[str, Any]]:
    """Synthetic timeline of processed clips for dashboard / zones views."""
    now = _utc_now()
    return [
        {
            "id": "nlp-001",
            "zone_id": "checkout-B-lane-4",
            "created_at": _iso(now - timedelta(minutes=2)),
            "transcript_redacted": (
                "This coupon was supposed to apply — I've been standing here "
                "for ten minutes. Get a manager now."
            ),
            # Google Natural Language style (spec §3.4)
            "sentiment_score": -0.62,
            "sentiment_magnitude": 0.88,
            "sentiment_label": None,
            "sentence_sentiments": [
                {"text": "This coupon was supposed to apply", "score": -0.4, "magnitude": 0.5},
                {"text": "I've been standing here for ten minutes.", "score": -0.75, "magnitude": 0.9},
                {"text": "Get a manager now.", "score": -0.85, "magnitude": 0.95},
            ],
            "topics": ["coupon", "wait_time", "escalation"],
            "backends": {"asr": "google", "sentiment": "google", "topics": "lexicon"},
        },
        {
            "id": "nlp-002",
            "zone_id": "checkout-B-lane-2",
            "created_at": _iso(now - timedelta(minutes=8)),
            "transcript_redacted": "Card reader worked fine, thanks.",
            "sentiment_score": 0.35,
            "sentiment_magnitude": 0.4,
            "sentiment_label": None,
            "sentence_sentiments": [
                {"text": "Card reader worked fine, thanks.", "score": 0.35, "magnitude": 0.4},
            ],
            "topics": ["payment"],
            "backends": {"asr": "google", "sentiment": "google", "topics": "lexicon"},
        },
        {
            "id": "nlp-003",
            "zone_id": "service-desk-1",
            "created_at": _iso(now - timedelta(minutes=15)),
            "transcript_redacted": "I need a price match on this item from your website.",
            "sentiment_score": -0.15,
            "sentiment_magnitude": 0.55,
            "sentiment_label": None,
            "topics": ["price_match", "returns"],
            "backends": {"asr": "local", "sentiment": "google", "topics": "lexicon"},
        },
    ]


MOCK_NLP_RESULTS: list[dict[str, Any]] = _demo_nlp_results()

# Rows produced by POST /api/ingest/audio (in-memory; prepend so they appear first in time-sort)
_INGESTED_NLP: list[dict[str, Any]] = []


# ---------------------------------------------------------------------------
# Alerts (spec §4.5 — fusion engine output)
# ---------------------------------------------------------------------------
def _demo_alerts() -> list[dict[str, Any]]:
    now = _utc_now()
    return [
        {
            "id": "alert-001",
            "zone_id": "checkout-B-lane-4",
            "severity": "high",
            "summary": (
                "Elevated negative sentiment + escalation language · "
                "coupon / wait time"
            ),
            "topics": ["coupon", "wait_time", "escalation"],
            "created_at": _iso(now - timedelta(minutes=3)),
            "acknowledged_at": None,
            "suggested_action": (
                "Open secondary lane; authorize supervisor override per policy."
            ),
        },
        {
            "id": "alert-002",
            "zone_id": "checkout-B-lane-4",
            "severity": "medium",
            "summary": "Sustained tension above threshold (rolling 5 min window)",
            "topics": ["coupon"],
            "created_at": _iso(now - timedelta(minutes=18)),
            "acknowledged_at": _iso(now - timedelta(minutes=10)),
            "suggested_action": "Monitor lane; consider backup cashier.",
        },
    ]


MOCK_ALERTS: list[dict[str, Any]] = _demo_alerts()


# ---------------------------------------------------------------------------
# Settings placeholder (spec §4.6 — wired to real persistence later)
# ---------------------------------------------------------------------------
MOCK_SETTINGS: dict[str, Any] = {
    "tension_threshold_high": 65,
    "alert_cooldown_seconds": 120,
    "retention_days_transcript": 30,
    "asr_backend": "google",
    "sentiment_backend": "google",
}


# Demo-only: in-memory ack so the UI can dismiss alerts without a DB.
# TODO: replace with UPDATE alerts SET acknowledged_at = now() WHERE id = ?
_ACKED_DEMO: set[str] = set()


def get_open_alerts() -> list[dict[str, Any]]:
    """Alerts where acknowledged_at is null — manager inbox."""
    return [
        a
        for a in MOCK_ALERTS
        if a["acknowledged_at"] is None and a["id"] not in _ACKED_DEMO
    ]


def acknowledge_alert(alert_id: str) -> bool:
    """Mark alert acknowledged for this server process (demo)."""
    if not any(a["id"] == alert_id for a in MOCK_ALERTS):
        return False
    _ACKED_DEMO.add(alert_id)
    return True


def get_zones() -> list[dict[str, Any]]:
    return MOCK_ZONES


def touch_zone_telemetry(zone_id: str) -> None:
    """Heartbeat: refresh last_seen only (spec §4.2 telemetry)."""
    for z in MOCK_ZONES:
        if z["id"] == zone_id:
            z["last_seen_ms"] = int(_utc_now().timestamp() * 1000)
            break


def touch_zone_after_ingest(zone_id: str, sentiment_score: float) -> None:
    """Update last_seen and a simple tension snapshot for demo UI."""
    for z in MOCK_ZONES:
        if z["id"] != zone_id:
            continue
        z["last_seen_ms"] = int(_utc_now().timestamp() * 1000)
        z["tension_score"] = max(0, min(100, int(50 - 50 * float(sentiment_score))))
        z["status"] = (
            "attention" if sentiment_score < -0.12 or z["tension_score"] > 58 else "ok"
        )
        break


def append_ingested_nlp(row: dict[str, Any]) -> dict[str, Any]:
    """Stamp time and store; returned row is safe to return in JSON."""
    row = {**row, "created_at": _iso(_utc_now())}
    _INGESTED_NLP.insert(0, row)
    return row


def maybe_add_alert_from_ingest(
    zone_id: str,
    *,
    sentiment_score: float,
    topics: list[str],
    transcript_snippet: str,
) -> None:
    """Simple fusion stub: negative VADER + topics → optional alert row."""
    if sentiment_score > -0.35:
        return
    sev = "high" if sentiment_score < -0.55 else "medium"
    summary = (
        f"Live ingest: sentiment {sentiment_score:.2f}"
        + (f" · {', '.join(topics[:4])}" if topics else "")
    )
    snippet = transcript_snippet[:180] + ("…" if len(transcript_snippet) > 180 else "")
    MOCK_ALERTS.insert(
        0,
        {
            "id": f"alert-{uuid.uuid4().hex[:10]}",
            "zone_id": zone_id,
            "severity": sev,
            "summary": summary,
            "topics": topics or ["general"],
            "created_at": _iso(_utc_now()),
            "acknowledged_at": None,
            "suggested_action": f"Review transcript: {snippet}",
        },
    )


def get_nlp_results(limit: int = 50) -> list[dict[str, Any]]:
    combined = _INGESTED_NLP + MOCK_NLP_RESULTS
    rows = sorted(combined, key=lambda x: x["created_at"], reverse=True)
    return rows[:limit]


def get_alerts_history() -> list[dict[str, Any]]:
    def effective_ack(a: dict[str, Any]) -> str | None:
        if a["id"] in _ACKED_DEMO:
            return a.get("acknowledged_at") or _iso(_utc_now())
        return a.get("acknowledged_at")

    rows = []
    for a in MOCK_ALERTS:
        row = {**a, "acknowledged_at": effective_ack(a)}
        rows.append(row)
    return sorted(rows, key=lambda x: x["created_at"], reverse=True)


def get_settings() -> dict[str, Any]:
    return dict(MOCK_SETTINGS)
