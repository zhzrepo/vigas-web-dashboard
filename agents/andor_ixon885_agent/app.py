from __future__ import annotations

"""Standalone Andor iXon 885 CCD Agent for VIGAS.

This process runs on the camera-control computer.  The main VIGAS backend talks
with it through the existing CCD Agent protocol:

    POST /connect
    POST /disconnect
    POST /settings
    POST /start
    POST /single-shot
    POST /stop
    GET  /status
    WS   /ws/frames

The WebSocket sends one JSON text frame followed by one binary uint16 frame for
every camera frame.  This matches services/ccd_camera.py in the uploaded VIGAS
frontend/backend package.
"""

import argparse
import atexit
import base64
import hashlib
import json
import os
import signal
import socket
import struct
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from andor_ixon885 import AndorIXon885Camera, SimulatedAndorIXon885Camera


_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def make_camera() -> AndorIXon885Camera:
    if _env_bool("ANDOR_SIMULATE", False):
        return SimulatedAndorIXon885Camera()

    backend = os.getenv("ANDOR_CAMERA_BACKEND", "pylablib").strip().lower()
    if backend in {"pylablib", "pll"}:
        from andor_pylablib import PylablibAndorIXon885Camera

        return PylablibAndorIXon885Camera(
            sdk2_path=(
                os.getenv("ANDOR_SDK2_PATH")
                or os.getenv("ANDOR_SDK2_DIR")
                or os.getenv("PYLABLIB_ANDOR_SDK2_PATH")
                or os.getenv("ANDOR_DRIVER_DIR")
                or r"C:\Program Files\Andor SOLIS"
            ),
            camera_index=int(os.getenv("ANDOR_CAMERA_INDEX", "0")),
        )
    if backend in {"ctypes", "legacy", "direct"}:
        return AndorIXon885Camera(
            sdk_library=os.getenv("ANDOR_SDK2_LIBRARY", "atmcd64d.dll"),
            driver_dir=os.getenv("ANDOR_DRIVER_DIR", ""),
        )
    raise RuntimeError(
        f"Unsupported ANDOR_CAMERA_BACKEND={backend!r}. "
        "Use pylablib, ctypes, or set ANDOR_SIMULATE=1."
    )


def _env_int(name: str, default: int | None = None) -> int | None:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw.strip())


def startup_camera_payload() -> dict[str, Any]:
    """Settings applied when the agent initializes the camera at process startup."""
    payload: dict[str, Any] = {
        "cooler": _env_bool("ANDOR_AGENT_COOLER_ON_STARTUP", True),
    }
    target_temperature_c = _env_int("ANDOR_AGENT_TARGET_TEMPERATURE_C", None)
    if target_temperature_c is not None:
        payload["target_temperature_c"] = target_temperature_c
    return payload


def connect_camera_on_startup(state: "AgentState") -> None:
    """Initialize the SDK camera and request cooler-on before the HTTP server starts.

    Acquisition is not started here. The goal is only to let the EMCCD cool down
    as soon as the standalone CCD Agent is launched, instead of waiting for the
    VIGAS backend/browser to call /connect.
    """
    if not _env_bool("ANDOR_AGENT_CONNECT_ON_STARTUP", True):
        print("Camera initialization on agent startup is disabled by ANDOR_AGENT_CONNECT_ON_STARTUP=0.", flush=True)
        return
    payload = startup_camera_payload()
    try:
        status = state.camera.connect(payload)
        print(
            "Camera initialized at agent startup "
            f"(cooler={int(bool(payload.get('cooler', True)))}, "
            f"target_temperature_c={status.get('target_temperature_c')}).",
            flush=True,
        )
    except Exception as exc:
        # Keep the control server alive so the operator can inspect /status and
        # retry /connect after fixing SDK/camera ownership issues.
        print(
            "Startup camera initialization warning: "
            f"{exc}. The agent will keep running; /connect can be retried later.",
            flush=True,
        )


class AgentState:
    def __init__(self, camera: AndorIXon885Camera) -> None:
        self.camera = camera
        self.shutdown_event = threading.Event()
        self.heartbeat_interval_s = float(os.getenv("ANDOR_AGENT_HEARTBEAT_INTERVAL_SECONDS", "30"))
        self.heartbeat_timeout_s = float(os.getenv("ANDOR_AGENT_HEARTBEAT_TIMEOUT_SECONDS", "150"))
        self.heartbeat_check_interval_s = float(os.getenv("ANDOR_AGENT_HEARTBEAT_CHECK_INTERVAL_SECONDS", "5"))
        self.live_client_timeout_s = float(os.getenv("ANDOR_AGENT_LIVE_CLIENT_TIMEOUT_SECONDS", str(self.heartbeat_timeout_s)))
        self.cooler_off_on_exit = _env_bool("ANDOR_AGENT_COOLER_OFF_ON_EXIT", False)
        self._live_client_lock = threading.Lock()
        self._live_clients: dict[str, dict[str, Any]] = {}
        self._heartbeat_lock = threading.Lock()
        self._last_heartbeat_monotonic: float | None = None
        self._last_heartbeat_wall_time: float | None = None
        self._last_heartbeat_source: str | None = None
        self._last_heartbeat_payload: dict[str, Any] = {}
        self._cleanup_lock = threading.Lock()
        self._cleanup_done = False

    def mark_heartbeat(self, payload: dict[str, Any] | None = None, *, source: str = "heartbeat", peer: tuple[str, int] | None = None) -> None:
        now_mono = time.monotonic()
        now_wall = time.time()
        payload = payload or {}
        with self._heartbeat_lock:
            self._last_heartbeat_monotonic = now_mono
            self._last_heartbeat_wall_time = now_wall
            self._last_heartbeat_source = source
            self._last_heartbeat_payload = dict(payload or {})
        # Heartbeats keep only already-registered live clients alive.  /start is
        # what creates a live client; this prevents a status-only browser from
        # extending an acquisition it never joined.
        self._touch_live_clients(self._client_ids_from_payload(payload), payload=payload, peer=peer, create=False)

    def heartbeat_snapshot(self) -> dict[str, Any]:
        with self._heartbeat_lock:
            last_mono = self._last_heartbeat_monotonic
            last_wall = self._last_heartbeat_wall_time
            source = self._last_heartbeat_source
        age = (time.monotonic() - last_mono) if last_mono is not None else None
        return {
            "heartbeat_interval_s": self.heartbeat_interval_s,
            "heartbeat_timeout_s": self.heartbeat_timeout_s,
            "heartbeat_check_interval_s": self.heartbeat_check_interval_s,
            "last_heartbeat_unix_s": last_wall,
            "last_heartbeat_age_s": age,
            "last_heartbeat_source": source,
            "heartbeat_timed_out": bool(age is not None and age > self.heartbeat_timeout_s),
        }

    def _client_ids_from_payload(self, payload: dict[str, Any] | None) -> list[str]:
        payload = payload or {}
        ids: list[str] = []
        active = payload.get("active_client_ids")
        if isinstance(active, (list, tuple, set)):
            ids.extend(str(item).strip() for item in active if str(item).strip())
        client_id = payload.get("client_id") or payload.get("ccd_client_id") or payload.get("window_id")
        if client_id not in (None, ""):
            ids.append(str(client_id).strip())
        # Preserve ordering while removing duplicates.
        seen: set[str] = set()
        unique: list[str] = []
        for cid in ids:
            if cid and cid not in seen:
                seen.add(cid)
                unique.append(cid)
        return unique

    def _fallback_client_id(self, payload: dict[str, Any] | None = None, *, peer: tuple[str, int] | None = None) -> str:
        payload = payload or {}
        backend_id = payload.get("backend_client_id") or payload.get("client") or "legacy"
        peer_host = peer[0] if peer else "unknown"
        return f"{peer_host}:{backend_id}"

    def _touch_live_clients(
        self,
        client_ids: list[str],
        *,
        payload: dict[str, Any] | None = None,
        peer: tuple[str, int] | None = None,
        create: bool = False,
    ) -> None:
        if not client_ids and create:
            client_ids = [self._fallback_client_id(payload, peer=peer)]
        if not client_ids:
            return
        now_mono = time.monotonic()
        now_wall = time.time()
        with self._live_client_lock:
            for cid in client_ids:
                if not cid:
                    continue
                entry = self._live_clients.get(cid)
                if entry is None:
                    if not create:
                        continue
                    entry = {}
                    self._live_clients[cid] = entry
                entry.update(
                    {
                        "client_id": cid,
                        "last_seen_monotonic": now_mono,
                        "last_seen_unix_s": now_wall,
                        "peer": peer[0] if peer else None,
                        "backend_client_id": (payload or {}).get("backend_client_id"),
                    }
                )

    def _remove_live_clients(self, client_ids: list[str], *, payload: dict[str, Any] | None = None, peer: tuple[str, int] | None = None) -> None:
        if not client_ids:
            client_ids = [self._fallback_client_id(payload, peer=peer)]
        with self._live_client_lock:
            for cid in client_ids:
                self._live_clients.pop(cid, None)

    def live_client_snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._live_client_lock:
            clients = []
            for cid, entry in sorted(self._live_clients.items()):
                last_seen = entry.get("last_seen_monotonic")
                age = (now - float(last_seen)) if last_seen is not None else None
                clients.append(
                    {
                        "client_id": cid,
                        "peer": entry.get("peer"),
                        "backend_client_id": entry.get("backend_client_id"),
                        "last_seen_unix_s": entry.get("last_seen_unix_s"),
                        "age_s": age,
                    }
                )
        return {
            "active_client_count": len(clients),
            "active_clients": [item["client_id"] for item in clients],
            "live_clients": clients,
            "live_client_timeout_s": self.live_client_timeout_s,
        }

    def prune_stale_live_clients(self) -> list[str]:
        now = time.monotonic()
        stale: list[str] = []
        with self._live_client_lock:
            for cid, entry in list(self._live_clients.items()):
                last_seen = entry.get("last_seen_monotonic")
                if last_seen is None or (now - float(last_seen)) > self.live_client_timeout_s:
                    stale.append(cid)
                    self._live_clients.pop(cid, None)
        return stale

    def live_client_count(self) -> int:
        with self._live_client_lock:
            return len(self._live_clients)

    def start_live_client(self, payload: dict[str, Any] | None = None, *, peer: tuple[str, int] | None = None) -> dict[str, Any]:
        payload = payload or {}
        client_ids = self._client_ids_from_payload(payload)
        with self._live_client_lock:
            already_had_clients = bool(self._live_clients)
        already_acquiring = self.camera.is_acquiring()
        self._touch_live_clients(client_ids, payload=payload, peer=peer, create=True)
        try:
            if already_had_clients or already_acquiring:
                # Join existing acquisition; do not reapply settings while SDK2 is live.
                status = self.camera.status()
            else:
                status = self.camera.start(payload)
        except Exception:
            self._remove_live_clients(client_ids, payload=payload, peer=peer)
            raise
        return self.with_agent_status(status)

    def stop_live_client(self, payload: dict[str, Any] | None = None, *, peer: tuple[str, int] | None = None) -> dict[str, Any]:
        payload = payload or {}
        client_ids = self._client_ids_from_payload(payload)
        self._remove_live_clients(client_ids, payload=payload, peer=peer)
        if self.live_client_count() == 0 and self.camera.is_acquiring():
            status = self.camera.stop()
        else:
            status = self.camera.status()
        return self.with_agent_status(status)

    def with_agent_status(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = dict(payload)
        result.update(self.heartbeat_snapshot())
        result.update(self.live_client_snapshot())
        return result

    def cleanup_camera(self, reason: str = "agent shutdown") -> None:
        """Best-effort stop-live/release path used for normal agent exits.

        Normal agent exit follows this policy:
          1. stop live acquisition;
          2. optionally turn the cooler off only if configured;
          3. release the SDK camera handle.
        """
        with self._cleanup_lock:
            if self._cleanup_done:
                return
            self._cleanup_done = True

        print(f"Cleaning up Andor camera before exit ({reason})...", flush=True)
        try:
            self.camera.stop()
        except Exception as exc:
            print(f"Camera stop warning during cleanup: {exc}", flush=True)

        if self.cooler_off_on_exit:
            try:
                print("Turning camera cooler off before exit because ANDOR_AGENT_COOLER_OFF_ON_EXIT is enabled...", flush=True)
                self.camera.cooler_off()
            except Exception as exc:
                print(f"Camera cooler-off warning during cleanup: {exc}", flush=True)

        try:
            self.camera.disconnect()
        except Exception as exc:
            print(f"Camera release warning during cleanup: {exc}", flush=True)


class AndorAgentHandler(BaseHTTPRequestHandler):
    server_version = "VIGASAndorIXon885Agent/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def state(self) -> AgentState:
        return self.server.state  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:
        if _env_bool("ANDOR_AGENT_QUIET", False):
            return
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def handle(self) -> None:
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # A browser tab or the VIGAS backend may close a keep-alive HTTP
            # socket while the agent is reading the next request.  On Windows
            # this is often printed by http.server as WinError 10054.  It is
            # harmless and should not look like a camera fault.
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) in {10053, 10054}:
                return
            raise

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            decoded = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON body: {exc}") from exc
        if not isinstance(decoded, dict):
            raise ValueError("JSON body must be an object")
        return decoded

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(data)

    def _send_error_json(self, message: str, status: int = 500) -> None:
        self._send_json({"ok": False, "error": message}, status=status)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_json({"ok": True})

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path == "/ws/frames":
            self._handle_websocket()
            return
        if path in {"/status", "/api/camera/status"}:
            self._send_json(self.state.with_agent_status(self.state.camera.status()))
            return
        if path in {"/", "/health"}:
            self._send_json({"ok": True, "service": "andor_ixon885_agent", "status": self.state.with_agent_status(self.state.camera.status())})
            return
        self._send_error_json(f"Unknown endpoint: {path}", status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/") or "/"
        aliases = {
            "/api/camera/connect": "/connect",
            "/api/camera/disconnect": "/disconnect",
            "/api/camera/configure": "/settings",
            "/api/camera/settings": "/settings",
            "/api/camera/start": "/start",
            "/api/camera/single-shot": "/single-shot",
            "/api/camera/single_shot": "/single-shot",
            "/api/camera/stop": "/stop",
            "/api/camera/heartbeat": "/heartbeat",
        }
        path = aliases.get(path, path)
        try:
            payload = self._read_json_body()
            camera = self.state.camera
            if path in {"/connect", "/settings", "/start", "/single-shot", "/stop", "/disconnect", "/heartbeat"}:
                self.state.mark_heartbeat(payload, source=path, peer=self.client_address)
            if path == "/connect":
                self._send_json(self.state.with_agent_status(camera.connect(payload)))
            elif path == "/disconnect":
                if self.state.live_client_count() > 0:
                    status = self.state.with_agent_status(camera.status())
                    status["warning"] = "Disconnect ignored because one or more live clients are still acquiring. Stop all clients first."
                    self._send_json(status)
                else:
                    self._send_json(self.state.with_agent_status(camera.disconnect()))
            elif path == "/settings":
                self._send_json(self.state.with_agent_status(camera.settings_update(payload)))
            elif path == "/start":
                self._send_json(self.state.start_live_client(payload, peer=self.client_address))
            elif path == "/single-shot":
                self._send_json(self.state.with_agent_status(camera.single_shot(payload)))
            elif path == "/stop":
                self._send_json(self.state.stop_live_client(payload, peer=self.client_address))
            elif path == "/heartbeat":
                self._send_json(self.state.with_agent_status(camera.status()))
            else:
                self._send_error_json(f"Unknown endpoint: {path}", status=HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_error_json(str(exc), status=HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_error_json(str(exc), status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def _handle_websocket(self) -> None:
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            self._send_error_json("Missing Sec-WebSocket-Key", status=HTTPStatus.BAD_REQUEST)
            return
        accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
        response = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n"
            "\r\n"
        )
        self.connection.sendall(response.encode("ascii"))
        self.connection.settimeout(1.0)
        self._stream_frames_until_closed()

    def _send_ws_frame(self, payload: bytes | str, *, opcode: int) -> None:
        if isinstance(payload, str):
            data = payload.encode("utf-8")
        else:
            data = payload
        header = bytearray([0x80 | (opcode & 0x0F)])
        length = len(data)
        if length < 126:
            header.append(length)
        elif length <= 0xFFFF:
            header.append(126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", length))
        self.connection.sendall(bytes(header))
        if data:
            self.connection.sendall(data)

    def _stream_frames_until_closed(self) -> None:
        after_frame_id = -1
        last_status_time = 0.0
        while not self.state.shutdown_event.is_set():
            try:
                meta, frame = self.state.camera.wait_for_frame(after_frame_id=after_frame_id, timeout=1.0)
                if frame is None:
                    # Send a low-rate status text frame so clients can see that
                    # the agent is alive even before the first camera frame.
                    now = time.monotonic()
                    if now - last_status_time > 5.0:
                        self._send_ws_frame(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), opcode=0x1)
                        last_status_time = now
                    continue
                after_frame_id = int(meta.get("frame_id", after_frame_id + 1))
                self._send_ws_frame(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), opcode=0x1)
                self._send_ws_frame(frame, opcode=0x2)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, socket.timeout):
                break
            except OSError:
                break


class AndorAgentServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler_class: type[BaseHTTPRequestHandler], state: AgentState) -> None:
        super().__init__(server_address, handler_class)
        self.state = state


def run_heartbeat_monitor(state: AgentState) -> None:
    while not state.shutdown_event.wait(max(1.0, state.heartbeat_check_interval_s)):
        try:
            if not state.camera.is_acquiring():
                continue

            stale = state.prune_stale_live_clients()
            if stale:
                print(
                    "Live-client timeout: removed stale CCD clients: " + ", ".join(stale),
                    flush=True,
                )

            if state.live_client_count() > 0:
                continue

            heartbeat = state.heartbeat_snapshot()
            age = heartbeat.get("last_heartbeat_age_s")
            timed_out = age is None or float(age) > state.heartbeat_timeout_s
            if not timed_out:
                continue
            if age is None:
                message = (
                    "Heartbeat timeout: live acquisition has no registered clients and no "
                    "heartbeat from the VIGAS backend; stopping live acquisition."
                )
            else:
                message = (
                    f"Heartbeat timeout: no registered CCD clients remain and no heartbeat "
                    f"for {float(age):.1f} s > {state.heartbeat_timeout_s:.1f} s; "
                    "stopping live acquisition."
                )
            print(message, flush=True)
            try:
                state.camera.set_warning(message)
            except Exception:
                pass
            state.camera.stop()
        except Exception as exc:
            print(f"Heartbeat monitor warning: {exc}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the VIGAS Andor iXon 885 CCD Agent.")
    parser.add_argument("--host", default=os.getenv("ANDOR_AGENT_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("ANDOR_AGENT_PORT", "20013")))
    parser.add_argument("--simulate", action="store_true", help="Use simulated frames instead of the Andor SDK2 camera.")
    args = parser.parse_args()

    if args.simulate:
        os.environ["ANDOR_SIMULATE"] = "1"

    camera = make_camera()
    state = AgentState(camera)
    connect_camera_on_startup(state)
    atexit.register(state.cleanup_camera, "atexit")
    heartbeat_thread = threading.Thread(target=run_heartbeat_monitor, args=(state,), name="AndorAgentHeartbeatMonitor", daemon=True)
    heartbeat_thread.start()
    server = AndorAgentServer((args.host, args.port), AndorAgentHandler, state)

    def request_shutdown(signum: int, _frame: object) -> None:
        print(f"Received signal {signum}; stopping agent...", flush=True)
        state.shutdown_event.set()
        state.cleanup_camera(f"signal {signum}")
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, request_shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_shutdown)

    mode = "SIMULATION" if _env_bool("ANDOR_SIMULATE", False) else f"ANDOR SDK2 / {os.getenv('ANDOR_CAMERA_BACKEND', 'pylablib')}"
    print("VIGAS Andor iXon 885 CCD Agent is running.", flush=True)
    print(f"Mode: {mode}", flush=True)
    print(f"HTTP control: http://{args.host}:{args.port}", flush=True)
    print(f"Frame stream: ws://{args.host}:{args.port}/ws/frames", flush=True)
    print(f"Heartbeat: backend sends every {state.heartbeat_interval_s:.0f} s; agent stops live after {state.heartbeat_timeout_s:.0f} s without heartbeat.", flush=True)
    print(f"Connect camera on agent startup: {int(_env_bool('ANDOR_AGENT_CONNECT_ON_STARTUP', True))}", flush=True)
    print(f"Cooler on at agent startup: {int(_env_bool('ANDOR_AGENT_COOLER_ON_STARTUP', True))}", flush=True)
    print(f"Cooler off on agent exit: {int(state.cooler_off_on_exit)}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)

    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        state.shutdown_event.set()
        state.cleanup_camera("serve_forever exit")
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
