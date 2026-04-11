"""
Mometum — Flask application package.

The frontend and JSON routes are implemented first. Ingest, workers, and DB
will attach here later per TECHNICAL_SPECIFICATION.md.
"""

from pathlib import Path

from flask import Flask

# Project root (parent of this package) — templates/static live next to `app/`
_ROOT = Path(__file__).resolve().parent.parent


def create_app(config: dict | None = None) -> Flask:
    """
    Application factory. Keeps tests and future extensions (DB, auth) clean.

    Use ``flask_app`` for the Flask instance: ``import app.routes...`` would
    rebind the name ``app`` to the package and break ``return``.
    """
    flask_app = Flask(
        __name__,
        template_folder=str(_ROOT / "templates"),
        static_folder=str(_ROOT / "static"),
        static_url_path="/static",
    )
    flask_app.config.from_mapping(
        SECRET_KEY="dev-change-in-production",
        # Large enough for WAV uploads from mock ESP32 / devices (spec §4.2)
        MAX_CONTENT_LENGTH=32 * 1024 * 1024,
        # TODO: load from pydantic-settings / .env when backend lands
    )
    if config:
        flask_app.config.update(config)

    # --- Blueprints: web pages + JSON API (mock data now; DB later) ---
    from .routes.web import bp as web_bp
    from .routes.api import bp as api_bp

    flask_app.register_blueprint(web_bp)
    flask_app.register_blueprint(api_bp, url_prefix="/api")

    from app.extensions import sock

    sock.init_app(flask_app)
    from .routes import ws_ingest  # noqa: F401 — registers WebSocket /api/ws/ingest

    return flask_app
