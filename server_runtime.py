from __future__ import annotations

import atexit
import os
import signal
import threading
from typing import Any

from services.camera_manager import camera_manager
from services.ccd_ws_server import shutdown_ccd_websocket_server, start_ccd_websocket_server

_cleanup_lock = threading.Lock()
_cleanup_done = False
_handlers_installed = False


def cleanup_runtime() -> None:
    """Best-effort cleanup for normal VIGAS backend shutdown."""
    global _cleanup_done
    with _cleanup_lock:
        if _cleanup_done:
            return
        _cleanup_done = True

    try:
        camera_manager.stop_all()
    finally:
        shutdown_ccd_websocket_server()


def request_shutdown(signum: int, _frame: object) -> None:
    print(f"Received signal {signum}; stopping VIGAS backend...", flush=True)
    cleanup_runtime()
    raise SystemExit(0)


def install_runtime_shutdown_handlers() -> None:
    """Install process-exit cleanup once for the current Python process."""
    global _handlers_installed
    if _handlers_installed:
        return
    _handlers_installed = True

    atexit.register(cleanup_runtime)
    signal.signal(signal.SIGINT, request_shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_shutdown)


def start_runtime_services() -> None:
    """Start runtime side services that must not start during Flask app import."""
    start_ccd_websocket_server()


def print_startup_banner(host: str, port: int, server_name: str) -> None:
    print(f"VIGAS Web Dashboard server is running with {server_name}.", flush=True)
    print(f"Listening on: {host}:{port}", flush=True)
    ccd_ws_host = os.getenv("VIGAS_CCD_WS_HOST", "0.0.0.0")
    ccd_ws_port = os.getenv("VIGAS_CCD_WS_PORT", "20012")
    print(f"CCD WebSocket stream: ws://{ccd_ws_host}:{ccd_ws_port}/ws/ccd", flush=True)
    print("Press Ctrl+C to stop the server.", flush=True)


def run_waitress_server(app: Any) -> None:
    """Run the official production-like VIGAS backend entry point."""
    from waitress import serve

    host = os.getenv("VIGAS_SERVER_HOST", os.getenv("FLASK_HOST", "0.0.0.0"))
    port = int(os.getenv("VIGAS_SERVER_PORT", os.getenv("FLASK_PORT", "20011")))
    threads = int(os.getenv("VIGAS_SERVER_THREADS", "8"))

    install_runtime_shutdown_handlers()
    start_runtime_services()
    print_startup_banner(host, port, "Waitress")

    try:
        serve(app, host=host, port=port, threads=threads)
    finally:
        cleanup_runtime()


def run_flask_development_server(app: Any) -> None:
    """Run `python app.py` as a development-only entry point.

    The Flask reloader is disabled so the CCD WebSocket sidecar is not started
    twice when FLASK_DEBUG=1.
    """
    host = os.getenv("VIGAS_SERVER_HOST", os.getenv("FLASK_HOST", "127.0.0.1"))
    port = int(os.getenv("VIGAS_SERVER_PORT", os.getenv("FLASK_PORT", "20011")))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"

    install_runtime_shutdown_handlers()
    start_runtime_services()
    print_startup_banner(host, port, "Flask development server")

    try:
        app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)
    finally:
        cleanup_runtime()
