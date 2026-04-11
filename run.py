"""Development entrypoint: python run.py"""

import os
from app import create_app

flask_app = create_app()

if __name__ == "__main__":
    use_reloader = os.environ.get("FLASK_USE_RELOADER", "").strip().lower() in ("1", "true", "yes")
    print("\n  Momentum MVP Dashboard: http://127.0.0.1:5000\n")
    flask_app.run(host="127.0.0.1", port=5000, debug=True, use_reloader=use_reloader)
