"""
Development entrypoint: `python run.py`

Production: use waitress/gunicorn targeting `app:create_app` (TECHNICAL_SPECIFICATION §3.1).

Reloader: with ``debug=True``, the file watcher (especially watchdog on Windows) can reload on
changes under site-packages or random files, **restarting the server during a long POST** and
causing ``ConnectionResetError`` from clients (e.g. mic ingest). Auto-reload is **off** unless you set::

  set FLASK_USE_RELOADER=1
"""

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    use_reloader = os.environ.get("FLASK_USE_RELOADER", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    # debug=True enables the in-browser debugger; use_reloader is separate from that.
    app.run(host="127.0.0.1", port=5000, debug=True, use_reloader=use_reloader)
