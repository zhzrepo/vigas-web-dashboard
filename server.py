from __future__ import annotations

from app import create_app
from server_runtime import run_waitress_server

app = create_app()


if __name__ == "__main__":
    run_waitress_server(app)
