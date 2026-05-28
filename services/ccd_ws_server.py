from __future__ import annotations

import socketserver
import threading

import services.ccd_ws_state as ws_state
from services.ccd_ws_protocol import CCDWebSocketRequestHandler


class ThreadedCCDWebSocketServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_ccd_websocket_server() -> None:
    """Start the local CCD WebSocket sidecar server.

    This implementation intentionally uses only Python's standard library.
    Waitress serves the Flask HTTP app on port 20011 by default; this sidecar serves the
    raw CCD WebSocket stream on port 20012 by default.
    """
    with ws_state.WS_LOCK:
        if ws_state.WS_STARTED:
            return
        ws_state.WS_STARTED = True
        ws_state.WS_ERROR = None

        def run_server() -> None:
            host = ws_state.configured_host()
            port = ws_state.configured_port()
            try:
                with ThreadedCCDWebSocketServer((host, port), CCDWebSocketRequestHandler) as server:
                    ws_state.WS_SERVER = server
                    print(f"CCD WebSocket server listening on {host}:{port}/ws/ccd", flush=True)
                    server.serve_forever(poll_interval=0.5)
            except OSError as exc:
                ws_state.WS_ERROR = f"Failed to start CCD WebSocket server on {host}:{port}: {exc}"
                print(ws_state.WS_ERROR, flush=True)
            except Exception as exc:
                ws_state.WS_ERROR = f"CCD WebSocket server stopped unexpectedly: {exc}"
                print(ws_state.WS_ERROR, flush=True)

        ws_state.WS_THREAD = threading.Thread(target=run_server, name="CCDWebSocketServer", daemon=True)
        ws_state.WS_THREAD.start()



def shutdown_ccd_websocket_server() -> None:
    """Stop the local CCD WebSocket sidecar server if it was started."""
    with ws_state.WS_LOCK:
        server = ws_state.WS_SERVER
        thread = ws_state.WS_THREAD
        if server is None and not ws_state.WS_STARTED:
            return

    if server is not None:
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass

    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=2.0)

    with ws_state.WS_LOCK:
        ws_state.WS_SERVER = None
        ws_state.WS_THREAD = None
        ws_state.WS_STARTED = False
