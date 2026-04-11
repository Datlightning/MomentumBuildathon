"""
Server-rendered pages (Jinja2 + Tailwind).

TODO: Add Flask-Login / session guard for /settings when auth lands (spec §7).
"""

from flask import Blueprint, render_template

bp = Blueprint("web", __name__)


@bp.route("/")
def dashboard():
    """Primary ops view: open alerts + zone tension snapshot (spec §4.6)."""
    return render_template("index.html", page_title="Dashboard", page_id="dashboard")


@bp.route("/zones")
def zones():
    """Per-zone NLP snapshot table."""
    return render_template("zones.html", page_title="Zones", page_id="zones")


@bp.route("/alerts")
def alerts():
    """Full alert history with filters (client-side filter for now)."""
    return render_template("alerts.html", page_title="Alerts", page_id="alerts")


@bp.route("/settings")
def settings():
    """Thresholds & backend toggles — form posts to API later."""
    return render_template("settings.html", page_title="Settings", page_id="settings")


@bp.route("/browser-esp32")
def browser_esp32():
    """Mic capture page that POSTs multipart audio like mock_esp32_client.py."""
    return render_template("browser_esp32.html", page_title="Browser ESP32", page_id="browser_esp32")


@bp.route("/health")
def health():
    """Lightweight HTML health check for humans; JSON at /api/health."""
    return "<p>ok</p>", 200, {"Content-Type": "text/html; charset=utf-8"}
