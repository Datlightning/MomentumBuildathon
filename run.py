"""
Development entrypoint: `python run.py`

Production: use waitress/gunicorn targeting `app:create_app` (TECHNICAL_SPECIFICATION §3.1).
"""

from app import create_app

app = create_app()

if __name__ == "__main__":
    # debug=True only for local dev — never in production
    app.run(host="127.0.0.1", port=5000, debug=True)
