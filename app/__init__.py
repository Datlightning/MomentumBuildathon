"""Momentum — Flask application factory."""

from pathlib import Path
from flask import Flask

_ROOT = Path(__file__).resolve().parent.parent


def create_app():
    app = Flask(
        __name__,
        template_folder=str(_ROOT / "templates"),
        static_folder=str(_ROOT / "static"),
        static_url_path="/static",
    )
    app.config["SECRET_KEY"] = "momentum-hackathon-mvp"
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024

    from .models import init_db
    init_db()

    from .routes.web import bp as web_bp
    from .routes.api import bp as api_bp
    app.register_blueprint(web_bp)
    app.register_blueprint(api_bp, url_prefix="/api")

    return app
