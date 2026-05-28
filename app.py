from __future__ import annotations

from pathlib import Path

from flask import Flask, url_for

from app_runtime import cache_maintenance_before_request, cleanup_expired_cache_dirs
from routes import register_routes


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["JSON_SORT_KEYS"] = False

    static_root = Path(app.static_folder or "static")

    @app.context_processor
    def inject_static_url_helper():
        def static_url(filename: str) -> str:
            """Return a cache-busted URL for local static assets.

            The version is the file modification timestamp. This prevents the
            browser from reusing stale JS/CSS after the project is updated, while
            still allowing long-lived caching when files do not change.
            """
            try:
                version = int((static_root / filename).stat().st_mtime)
            except OSError:
                version = 0
            return url_for("static", filename=filename, v=version)

        return {"static_url": static_url}

    app.before_request(cache_maintenance_before_request)
    register_routes(app)
    cleanup_expired_cache_dirs(force=True)
    return app


if __name__ == "__main__":
    from server_runtime import run_flask_development_server

    run_flask_development_server(create_app())
