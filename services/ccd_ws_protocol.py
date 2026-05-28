from __future__ import annotations

import base64
import hashlib
import json
import select
import socket
import socketserver
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from services.camera_base import CameraError
from services.camera_manager import camera_manager
from services.ccd_api_helpers import normalize_source, with_ws_info
from services.ccd_viewer_state import register_viewer, unregister_viewer, camera_key
from services.ccd_ws_state import WS_GUID


def read_http_upgrade_request(sock: socket.socket) -> tuple[str, dict[str, list[str]], dict[str, str]]:
    """Read the browser's WebSocket upgrade request using only stdlib."""
    sock.settimeout(5.0)
    data = bytearray()
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("Client closed before WebSocket handshake completed")
        data.extend(chunk)
        if len(data) > 65536:
            raise ValueError("WebSocket handshake request is too large")

    header_text = data.decode("latin-1", errors="replace")
    lines = header_text.split("\r\n")
    request_line = lines[0]
    try:
        method, target, _version = request_line.split(" ", 2)
    except ValueError as exc:
        raise ValueError("Invalid WebSocket request line") from exc
    if method.upper() != "GET":
        raise ValueError("WebSocket handshake must use GET")

    parsed = urlparse(target)
    path = parsed.path or "/"
    query_params = parse_qs(parsed.query)
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    return path, query_params, headers


def send_handshake_response(sock: socket.socket, headers: dict[str, str]) -> None:
    key = headers.get("sec-websocket-key")
    if not key:
        raise ValueError("Missing Sec-WebSocket-Key")
    accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
    response = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n"
        "\r\n"
    )
    sock.sendall(response.encode("ascii"))


def send_ws_frame(sock: socket.socket, payload: bytes | str, *, opcode: int) -> None:
    """Send one unmasked server-to-client WebSocket frame."""
    if isinstance(payload, str):
        payload_bytes = payload.encode("utf-8")
    else:
        payload_bytes = payload

    length = len(payload_bytes)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if length < 126:
        header.append(length)
    elif length <= 0xFFFF:
        header.append(126)
        header.extend(length.to_bytes(2, "big"))
    else:
        header.append(127)
        header.extend(length.to_bytes(8, "big"))
    sock.sendall(bytes(header))
    if payload_bytes:
        sock.sendall(payload_bytes)


def recv_exact_ws(sock: socket.socket, nbytes: int) -> bytes:
    """Receive exactly nbytes from the browser side of the WebSocket."""
    chunks = bytearray()
    while len(chunks) < nbytes:
        chunk = sock.recv(nbytes - len(chunks))
        if not chunk:
            raise ConnectionAbortedError("CCD WebSocket client closed the TCP connection")
        chunks.extend(chunk)
    return bytes(chunks)


def read_client_ws_frame(sock: socket.socket) -> tuple[int, bytes]:
    """Read one masked client-to-server WebSocket frame.

    The CCD stream is server-push, but browsers still send a close frame when
    the user presses Stop Live or closes the tab. Reading it here is what lets
    the request handler leave serve_ccd_stream(), run its finally block,
    decrement active_viewers, and trigger the idle hardware stop.
    """
    previous_timeout = sock.gettimeout()
    sock.settimeout(0.5)
    try:
        header = recv_exact_ws(sock, 2)
        first, second = header[0], header[1]
        opcode = first & 0x0F
        masked = (second & 0x80) != 0
        length = second & 0x7F
        if length == 126:
            length = int.from_bytes(recv_exact_ws(sock, 2), "big")
        elif length == 127:
            length = int.from_bytes(recv_exact_ws(sock, 8), "big")
        if length > 1024 * 1024:
            raise ConnectionAbortedError("CCD WebSocket client frame is unexpectedly large")
        mask = recv_exact_ws(sock, 4) if masked else b""
        payload = recv_exact_ws(sock, length) if length else b""
        if masked and payload:
            payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        return opcode, payload
    finally:
        sock.settimeout(previous_timeout)


def drain_client_ws_control_frames(sock: socket.socket) -> None:
    """Process browser close/ping frames without blocking the CCD stream."""
    while True:
        readable, _, _ = select.select([sock], [], [], 0)
        if not readable:
            return
        opcode, payload = read_client_ws_frame(sock)
        if opcode == 0x8:  # close
            try:
                send_ws_frame(sock, payload, opcode=0x8)
            except OSError:
                pass
            raise ConnectionAbortedError("CCD WebSocket client requested close")
        if opcode == 0x9:  # ping
            send_ws_frame(sock, payload, opcode=0xA)
        # Pong, text, binary, and continuation frames are not used by the CCD
        # browser client. They are drained and ignored so they cannot keep a
        # stale viewer alive.


def send_json(sock: socket.socket, payload: dict[str, Any]) -> None:
    send_ws_frame(sock, json.dumps(payload, separators=(",", ":")), opcode=0x1)


def serve_ccd_stream(
    sock: socket.socket,
    source: str | None = None,
    agent_host: str | None = None,
    agent_port: int | None = None,
) -> None:
    last_frame_id = -1
    sock.settimeout(None)

    source_id = normalize_source(source)
    send_json(sock, with_ws_info(
        camera_manager.status(source=source_id, agent_host=agent_host, agent_port=agent_port),
        source=source_id,
        agent_host=agent_host,
        agent_port=agent_port,
    ))

    while True:
        drain_client_ws_control_frames(sock)
        meta, frame_bytes = camera_manager.wait_for_frame(
            source=source_id,
            agent_host=agent_host,
            agent_port=agent_port,
            after_frame_id=last_frame_id,
            timeout=1.0,
        )
        drain_client_ws_control_frames(sock)
        if frame_bytes is None:
            send_json(sock, with_ws_info(meta, source=source_id, agent_host=agent_host, agent_port=agent_port))
            time.sleep(0.2)
            continue

        last_frame_id = int(meta.get("frame_id", last_frame_id))
        send_json(sock, with_ws_info(meta, source=source_id, agent_host=agent_host, agent_port=agent_port))
        send_ws_frame(sock, frame_bytes, opcode=0x2)


class CCDWebSocketRequestHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:  # pragma: no cover - exercised by browser/manual integration
        sock: socket.socket = self.request
        try:
            path, query_params, headers = read_http_upgrade_request(sock)
            if path != "/ws/ccd":
                sock.sendall(b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n")
                return
            upgrade = headers.get("upgrade", "").lower()
            connection = headers.get("connection", "").lower()
            if upgrade != "websocket" or "upgrade" not in connection:
                sock.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
                return
            source = (query_params.get("camera_source") or query_params.get("source") or [None])[0]
            agent_host = (query_params.get("agent_host") or [None])[0]
            agent_port_raw = (query_params.get("agent_port") or [None])[0]
            client_id = (query_params.get("client_id") or query_params.get("ccd_client_id") or query_params.get("window_id") or [None])[0]
            try:
                agent_port = None if agent_port_raw in (None, "") else int(agent_port_raw)
                source_id = normalize_source(source)
                # Normalize here so all subsequent bookkeeping uses the exact
                # same camera instance key as HTTP status/control routes.
                agent_host, agent_port = camera_manager.normalize_agent_address(
                    source=source_id,
                    agent_host=agent_host,
                    agent_port=agent_port,
                )
                camera_key(source_id, agent_host, agent_port)
            except (ValueError, CameraError) as exc:
                body = str(exc).encode("utf-8", errors="replace")
                response = (
                    b"HTTP/1.1 400 Bad Request\r\n"
                    b"Connection: close\r\n"
                    b"Content-Type: text/plain; charset=utf-8\r\n"
                    + f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
                    + body
                )
                sock.sendall(response)
                return
            send_handshake_response(sock, headers)
            register_viewer(source_id, agent_host, agent_port)
            try:
                serve_ccd_stream(sock, source=source_id, agent_host=agent_host, agent_port=agent_port)
            finally:
                camera_manager.unregister_analysis_client(source=source_id, agent_host=agent_host, agent_port=agent_port, client_id=client_id)
                if client_id not in (None, ""):
                    try:
                        camera_manager.release_client(source=source_id, agent_host=agent_host, agent_port=agent_port, client_id=client_id)
                    except Exception as exc:
                        print(f"CCD client release failed for {client_id}: {exc}", flush=True)
                unregister_viewer(source_id, agent_host, agent_port)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return
        except Exception as exc:
            print(f"CCD WebSocket connection failed: {exc}", flush=True)
            return
