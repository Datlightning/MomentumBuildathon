"""Server-rendered pages."""

from flask import Blueprint, render_template

bp = Blueprint("web", __name__)


@bp.route("/")
def dashboard():
    return render_template("dashboard.html", page_title="Dashboard", page_id="dashboard")


@bp.route("/zones")
def zones():
    return render_template("zones.html", page_title="Zones", page_id="zones")


@bp.route("/alerts")
def alerts():
    return render_template("alerts.html", page_title="Alerts", page_id="alerts")


@bp.route("/settings")
def settings():
    return render_template("settings.html", page_title="Settings", page_id="settings")


@bp.route("/browser-esp32")
def browser_esp32():
    return render_template("browser_esp32.html", page_title="Browser ESP32", page_id="browser_esp32")


@bp.route("/health")
def health():
    return "<p>ok</p>", 200, {"Content-Type": "text/html; charset=utf-8"}
