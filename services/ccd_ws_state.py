from __future__ import annotations

import os
import socketserver
import threading
from typing import Any

WS_THREAD: threading.Thread | None = None
WS_LOCK = threading.Lock()
WS_STARTED = False
WS_ERROR: str | None = None
WS_SERVER: socketserver.ThreadingTCPServer | None = None
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def configured_host() -> str:
    return os.getenv("VIGAS_CCD_WS_HOST", "0.0.0.0")


def configured_port() -> int:
    return int(os.getenv("VIGAS_CCD_WS_PORT", "20012"))


def runtime_info() -> dict[str, Any]:
    return {
        "host": configured_host(),
        "port": configured_port(),
        "path": "/ws/ccd",
        "started": WS_STARTED,
        "error": WS_ERROR,
    }


def ws_server_debug_state() -> dict[str, Any]:
    server_address = None
    if WS_SERVER is not None:
        try:
            server_address = list(WS_SERVER.server_address)
        except Exception:
            server_address = None
    return {
        "started": WS_STARTED,
        "error": WS_ERROR,
        "configured_host": configured_host(),
        "configured_port": configured_port(),
        "server_address": server_address,
        "thread_alive": bool(WS_THREAD and WS_THREAD.is_alive()),
    }
