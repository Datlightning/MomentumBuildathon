"""Server-rendered pages."""

from flask import Blueprint, render_template

bp = Blueprint("web", __name__)


@bp.route("/")
def dashboard():
    return render_template("dashboard.html", page_title="Dashboard", page_id="dashboard")
