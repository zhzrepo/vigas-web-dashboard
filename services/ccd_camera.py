from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import numpy as np

from services.camera_base import CameraBackend, CameraError


def _coerce_exposure_ms(value: float) -> float:
    exposure_ms = float(value)
    if not math.isfinite(exposure_ms):
        raise ValueError("exposure_ms must be a finite numeric value")
    return max(exposure_ms, 1.0)


_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


@dataclass
class CCDAgentSettings:
    width: int = 1024
    height: int = 1024
    exposure_ms: float = 100.0
    gain: float = 0.0


class CCDAgentCamera(CameraBackend):
    """Backend proxy adapter for an external CCD Agent.

    Frame flow:
        CCD Agent ws://<host>:<port>/ws/frames -> VIGAS backend -> frontend /ws/ccd

    Control flow:
        frontend -> VIGAS HTTP routes -> CCD Agent JSON endpoints

    Expected external agent endpoints by default:
        POST /connect
        POST /disconnect
        POST /settings
        POST /start
        POST /stop
        GET  /status
        WS   /ws/frames

    The frame WebSocket is expected to send JSON metadata text frames followed
    by binary uint16 frames, matching the format that VIGAS sends to the browser.
    If a binary frame arrives without metadata, this adapter synthesizes basic
    metadata from the current settings.
    """

    camera_id = "ccd_agent"
    label = "CCD Agent"
    description = "External camera agent. VIGAS connects to the agent and proxies frames to the frontend."

    def __init__(self, agent_host: str | None = None, agent_port: int | None = None) -> None:
        self.settings = CCDAgentSettings()
        self.default_agent_host = os.getenv("VIGAS_CCD_AGENT_HOST", "127.0.0.1")
        self.default_agent_port = int(os.getenv("VIGAS_CCD_AGENT_PORT", "20013"))
        self._agent_host = str(agent_host).strip() if agent_host not in (None, "") else self.default_agent_host
        self._agent_port = int(agent_port) if agent_port not in (None, "") else self.default_agent_port
        self._control_base_url = self._make_control_base_url(self._agent_host, self._agent_port)
        self._backend_client_id = f"vigas-backend-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._active_client_ids: set[str] = set()
        self._frame_ws_path = os.getenv("VIGAS_CCD_AGENT_WS_PATH", "/ws/frames")
        self._heartbeat_interval_s = float(os.getenv("VIGAS_CCD_AGENT_HEARTBEAT_INTERVAL_SECONDS", "30"))
        self._heartbeat_stop_event = threading.Event()
        self._heartbeat_thread: threading.Thread | None = None
        self._last_heartbeat_error: str | None = None
        self._last_heartbeat_time = 0.0
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._connected = False
        self._acquiring = False
        self._available = True
        self._frame_id = 0
        self._frame_bytes: bytes | None = None
        self._pending_agent_meta: dict[str, Any] | None = None
        self._reader_thread: threading.Thread | None = None
        self._reader_stop_event = threading.Event()
        self._last_error: str | None = None
        self._last_warning: str | None = None
        self._last_agent_status: dict[str, Any] = {}
        self._metadata = self._empty_metadata()

    def _make_control_base_url(self, host: str, port: int) -> str:
        return f"http://{host}:{int(port)}"

    def _make_frame_ws_url(self) -> str:
        return f"ws://{self._agent_host}:{int(self._agent_port)}{self._frame_ws_path}"

    def _normalize_client_id(self, client_id: str | None = None) -> str:
        value = str(client_id).strip() if client_id not in (None, "") else ""
        return value or self._backend_client_id

    def _active_client_snapshot_locked(self) -> list[str]:
        return sorted(self._active_client_ids)

    def _add_active_client_locked(self, client_id: str | None = None) -> str:
        normalized = self._normalize_client_id(client_id)
        self._active_client_ids.add(normalized)
        return normalized

    def _discard_active_client_locked(self, client_id: str | None = None) -> str:
        normalized = self._normalize_client_id(client_id)
        self._active_client_ids.discard(normalized)
        return normalized

    def _empty_metadata(self) -> dict[str, Any]:
        return {
            "type": "status",
            "backend": self.camera_id,
            "camera_source": self.camera_id,
            "connected": self._connected,
            "available": self._available,
            "camera_model": self._metadata.get("camera_model") if hasattr(self, "_metadata") else None,
            "camera_type": self._metadata.get("camera_type") if hasattr(self, "_metadata") else None,
            "sensor_size": [self.settings.width, self.settings.height],
            "bit_depth": 16,
            "acquiring": self._acquiring,
            "frame_id": self._frame_id,
            "timestamp": None,
            "width": self.settings.width,
            "height": self.settings.height,
            "dtype": "uint16",
            "byte_order": "little_endian",
            "period_s": None,
            "fps_target": None,
            "settings": asdict(self.settings),
            "agent_host": self._agent_host,
            "agent_port": self._agent_port,
            "stream_mode": "backend_proxy",
            "frontend_stream": "/ws/ccd",
            "agent_frame_stream": self._make_frame_ws_url(),
            "heartbeat_interval_s": self._heartbeat_interval_s,
            "last_heartbeat_error": self._last_heartbeat_error,
            "temperature_c": None,
            "min": None,
            "max": None,
            "spot_center_x": None,
            "spot_center_y": None,
            "error": self._last_error,
            "warning": self._last_warning,
        }

    def descriptor(self) -> dict[str, Any]:
        return {
            "id": self.camera_id,
            "label": self.label,
            "description": self.description,
            "available": self._available,
            "connected": self._connected,
            "camera_model": self._metadata.get("camera_model"),
            "camera_type": self._metadata.get("camera_type"),
            "default_host": self.default_agent_host,
            "default_port": self.default_agent_port,
            "stream_mode": "backend_proxy",
        }

    def _set_agent_address_locked(self, agent_host: str | None = None, agent_port: int | None = None) -> None:
        if agent_host not in (None, ""):
            host = str(agent_host).strip()
            if not host:
                raise CameraError("Agent host must not be empty", status_code=400)
            self._agent_host = host
        if agent_port not in (None, ""):
            try:
                port = int(agent_port)
            except (TypeError, ValueError):
                raise CameraError("Agent port must be an integer", status_code=400)
            if port <= 0 or port > 65535:
                raise CameraError("Agent port must be between 1 and 65535", status_code=400)
            self._agent_port = port
        self._control_base_url = self._make_control_base_url(self._agent_host, self._agent_port)

    def _camera_payload(self, *, client_id: str | None = None, include_active_clients: bool = True) -> dict[str, Any]:
        with self._condition:
            active_client_ids = self._active_client_snapshot_locked() if include_active_clients else []
        normalized_client_id = self._normalize_client_id(client_id)
        return {
            "camera_source": self.camera_id,
            "client_id": normalized_client_id,
            "backend_client_id": self._backend_client_id,
            "active_client_ids": active_client_ids,
            "exposure_ms": self.settings.exposure_ms,
            "gain": self.settings.gain,
            "settings": asdict(self.settings),
        }

    def _http_json(self, method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 6.0) -> dict[str, Any]:
        url = f"{self._control_base_url}{path}"
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                if not raw:
                    return {"ok": True}
                try:
                    decoded = json.loads(raw.decode("utf-8"))
                    return decoded if isinstance(decoded, dict) else {"ok": True, "data": decoded}
                except json.JSONDecodeError:
                    return {"ok": True, "text": raw.decode("utf-8", errors="replace")}
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise CameraError(f"CCD Agent {path} returned HTTP {exc.code}: {body or exc.reason}", status_code=502)
        except urllib.error.URLError as exc:
            raise CameraError(f"Cannot reach CCD Agent at {self._control_base_url}: {exc.reason}", status_code=502)
        except TimeoutError:
            raise CameraError(f"Timed out while contacting CCD Agent at {self._control_base_url}", status_code=504)
        except OSError as exc:
            raise CameraError(f"CCD Agent communication failed: {exc}", status_code=502)

    def _refresh_agent_status(self, *, timeout: float = 1.5) -> dict[str, Any] | None:
        try:
            agent_status = self._http_json("GET", "/status", timeout=timeout)
        except CameraError as exc:
            with self._condition:
                self._available = False
                self._last_warning = str(exc)
                self._metadata["warning"] = self._last_warning
                self._metadata["available"] = False
                self._condition.notify_all()
            return None
        with self._condition:
            self._available = True
            self._merge_agent_status_locked(agent_status)
            if agent_status.get("connected") is not None:
                # Treat the Agent-reported physical connection as the connection
                # state shown to all VIGAS backends/browsers.  This lets machine B
                # open the page and immediately see that machine A already connected
                # the EMCCD Agent.
                self._connected = bool(agent_status.get("connected"))
                self._metadata["connected"] = self._connected
            if agent_status.get("acquiring") is not None:
                self._metadata["agent_acquiring"] = bool(agent_status.get("acquiring"))
            self._metadata["available"] = True
            self._condition.notify_all()
        return agent_status

    def _merge_agent_status_locked(self, agent_status: dict[str, Any] | None) -> None:
        if not agent_status:
            return
        self._last_agent_status = dict(agent_status)
        if agent_status.get("connected") is not None:
            self._metadata["agent_connected"] = bool(agent_status.get("connected"))
        if agent_status.get("acquiring") is not None:
            self._metadata["agent_acquiring"] = bool(agent_status.get("acquiring"))
        if agent_status.get("error") is not None:
            self._metadata["agent_error"] = agent_status.get("error")
        if agent_status.get("warning") is not None:
            self._metadata["agent_warning"] = agent_status.get("warning")
        settings = agent_status.get("settings")
        if isinstance(settings, dict):
            if settings.get("width") is not None:
                self.settings.width = int(settings.get("width"))
            if settings.get("height") is not None:
                self.settings.height = int(settings.get("height"))
            if settings.get("exposure_ms") is not None:
                self.settings.exposure_ms = float(settings.get("exposure_ms"))
            if settings.get("gain") is not None:
                self.settings.gain = float(settings.get("gain"))
        sensor_size = agent_status.get("sensor_size")
        if isinstance(sensor_size, (list, tuple)) and len(sensor_size) >= 2:
            try:
                self.settings.width = int(sensor_size[0])
                self.settings.height = int(sensor_size[1])
            except (TypeError, ValueError):
                pass
        for key in [
            "camera_model",
            "camera_type",
            "sensor_size",
            "bit_depth",
            "temperature_c",
            "target_temperature_c",
            "cooling",
            "cooling_stable",
            "temperature_status",
            "status",
            "state",
            "last_heartbeat_age_s",
            "heartbeat_timed_out",
            "active_client_count",
            "active_clients",
            "live_clients",
            "live_client_timeout_s",
        ]:
            if key in agent_status:
                self._metadata[key] = agent_status[key]

    def _heartbeat_payload(self) -> dict[str, Any]:
        payload = self._camera_payload()
        payload.update(
            {
                "type": "heartbeat",
                "client": "vigas_backend",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "interval_s": self._heartbeat_interval_s,
                "agent_host": self._agent_host,
                "agent_port": self._agent_port,
            }
        )
        return payload

    def _ensure_heartbeat_thread(self) -> None:
        with self._condition:
            if self._heartbeat_interval_s <= 0:
                return
            if self._heartbeat_thread is not None and self._heartbeat_thread.is_alive():
                return
            self._heartbeat_stop_event.clear()
            self._heartbeat_thread = threading.Thread(
                target=self._run_heartbeat_loop,
                name="CCDAgentHeartbeat",
                daemon=True,
            )
            self._heartbeat_thread.start()

    def _stop_heartbeat_thread(self) -> None:
        with self._condition:
            self._heartbeat_stop_event.set()
            thread = self._heartbeat_thread
            self._condition.notify_all()
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._condition:
            if self._heartbeat_thread is thread:
                self._heartbeat_thread = None

    def _run_heartbeat_loop(self) -> None:
        # Send one heartbeat immediately after connect/start, then every
        # VIGAS_CCD_AGENT_HEARTBEAT_INTERVAL_SECONDS seconds. If the VIGAS
        # backend process is killed or the control computer loses power, these
        # heartbeats stop and the CCD Agent will stop live acquisition after its
        # own timeout window.
        while not self._heartbeat_stop_event.is_set():
            with self._condition:
                connected = self._connected
            if not connected:
                break
            try:
                self._http_json("POST", "/heartbeat", self._heartbeat_payload(), timeout=3.0)
                with self._condition:
                    self._last_heartbeat_error = None
                    self._last_heartbeat_time = time.monotonic()
                    self._metadata["last_heartbeat_error"] = None
                    self._metadata["heartbeat_interval_s"] = self._heartbeat_interval_s
                    self._condition.notify_all()
            except Exception as exc:
                with self._condition:
                    self._last_heartbeat_error = str(exc)
                    self._metadata["last_heartbeat_error"] = self._last_heartbeat_error
                    self._metadata["warning"] = f"CCD Agent heartbeat failed: {exc}"
                    self._condition.notify_all()
            if self._heartbeat_stop_event.wait(max(1.0, self._heartbeat_interval_s)):
                break

    def connect(
        self,
        *,
        agent_host: str | None = None,
        agent_port: int | None = None,
        exposure_ms: float | None = None,
        gain: float | None = None,
    ) -> dict[str, Any]:
        with self._condition:
            requested_host = self._agent_host if agent_host in (None, "") else str(agent_host).strip()
            requested_port = self._agent_port if agent_port in (None, "") else int(agent_port)
            if self.is_acquiring_locked():
                # A second browser window may press Connect while another window
                # is already viewing this same CCD Agent source. Joining should
                # not stop/reconfigure the hardware stream. Only reject attempts
                # to change the agent endpoint while acquisition is running.
                if requested_host != self._agent_host or requested_port != self._agent_port:
                    raise CameraError(
                        "CCD Agent is already acquiring from another viewer. Stop all viewers of this source before changing Agent host/port.",
                        status_code=409,
                    )
                self._last_warning = None
                self._condition.notify_all()
                return self.status()

            self._set_agent_address_locked(agent_host, agent_port)
            if exposure_ms is not None:
                self.settings.exposure_ms = _coerce_exposure_ms(exposure_ms)
            if gain is not None:
                self.settings.gain = float(np.clip(gain, 0.0, 300.0))
            self._metadata["settings"] = asdict(self.settings)

        payload = self._camera_payload()
        agent_status = self._http_json("POST", "/connect", payload)
        with self._condition:
            self._connected = True
            self._available = True
            self._last_error = None
            self._last_warning = None
            self._metadata = self._empty_metadata()
            self._metadata["connected"] = True
            self._metadata["acquiring"] = self.is_acquiring_locked()
            self._merge_agent_status_locked(agent_status)
            if self._metadata.get("agent_acquiring") and not self.is_acquiring_locked():
                self._last_warning = (
                    "CCD Agent is already acquiring. This backend connected to the existing "
                    "agent session; click Start Live to attach the frame stream without changing hardware settings."
                )
                self._metadata["warning"] = self._last_warning
            self._condition.notify_all()
        self._ensure_heartbeat_thread()
        return self.status()

    def disconnect(self) -> dict[str, Any]:
        self.stop()
        error_message = None
        if self._connected:
            try:
                self._http_json("POST", "/disconnect", self._camera_payload())
            except CameraError as exc:
                error_message = str(exc)
        self._stop_heartbeat_thread()
        with self._condition:
            self._connected = False
            self._acquiring = False
            self._last_error = error_message
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            if error_message:
                raise CameraError(error_message, status_code=502)
            return self.status()

    def status(self) -> dict[str, Any]:
        # Always try to refresh the Agent state first.  This is what makes two
        # different VIGAS backends / computers show the same EMCCD connection,
        # acquisition, exposure, and gain state.
        self._refresh_agent_status(timeout=1.5)
        with self._condition:
            meta = dict(self._metadata)
            local_acquiring = self.is_acquiring_locked()
            agent_acquiring = bool(meta.get("agent_acquiring"))
            meta.update(
                {
                    "type": "status",
                    "backend": self.camera_id,
                    "camera_source": self.camera_id,
                    "connected": self._connected or bool(meta.get("agent_connected")),
                    "available": self._available,
                    "camera_model": meta.get("camera_model"),
                    "camera_type": meta.get("camera_type"),
                    "sensor_size": meta.get("sensor_size") or [self.settings.width, self.settings.height],
                    "bit_depth": meta.get("bit_depth") or 16,
                    # local_acquiring: this VIGAS backend has a frame proxy open.
                    # agent_acquiring: the physical EMCCD Agent reports hardware live.
                    # acquiring is the hardware/user-facing aggregate so a second
                    # computer can see ACQUIRING even before it joins the stream.
                    "local_acquiring": local_acquiring,
                    "acquiring": local_acquiring or agent_acquiring,
                    "agent_connected": meta.get("agent_connected"),
                    "agent_acquiring": agent_acquiring,
                    "agent_error": meta.get("agent_error"),
                    "agent_warning": meta.get("agent_warning"),
                    "active_client_count": meta.get("active_client_count"),
                    "active_clients": meta.get("active_clients"),
                    "live_clients": meta.get("live_clients"),
                    "backend_client_id": self._backend_client_id,
                    "backend_active_client_ids": self._active_client_snapshot_locked(),
                    "frame_id": self._frame_id,
                    "width": self.settings.width,
                    "height": self.settings.height,
                    "dtype": "uint16",
                    "byte_order": "little_endian",
                    "settings": asdict(self.settings),
                    "agent_host": self._agent_host,
                    "agent_port": self._agent_port,
                    "stream_mode": "backend_proxy",
                    "frontend_stream": "/ws/ccd",
                    "agent_frame_stream": self._make_frame_ws_url(),
                    "heartbeat_interval_s": self._heartbeat_interval_s,
                    "last_heartbeat_error": self._last_heartbeat_error,
                    "last_heartbeat_age_s": (time.monotonic() - self._last_heartbeat_time) if self._last_heartbeat_time else None,
                    "error": self._last_error,
                    "warning": self._last_warning,
                }
            )
            return meta

    def update_settings(self, *, exposure_ms: float | None = None, gain: float | None = None) -> dict[str, Any]:
        with self._condition:
            if exposure_ms is not None:
                self.settings.exposure_ms = _coerce_exposure_ms(exposure_ms)
            if gain is not None:
                self.settings.gain = float(np.clip(gain, 0.0, 300.0))
            self._metadata["settings"] = asdict(self.settings)
            self._condition.notify_all()

        if self._connected:
            try:
                settings_timeout_s = float(os.getenv("CCD_AGENT_SETTINGS_TIMEOUT_SECONDS", "12.0"))
                agent_status = self._http_json("POST", "/settings", self._camera_payload(), timeout=settings_timeout_s)
                with self._condition:
                    self._last_warning = None
                    self._merge_agent_status_locked(agent_status)
            except CameraError as exc:
                # Keep the local UI responsive even if the optional settings endpoint
                # is not implemented yet. /start and /connect will still send the
                # latest settings.
                with self._condition:
                    self._last_warning = str(exc)
                    self._metadata["warning"] = self._last_warning
        return self.status()

    def _wait_for_reader_thread_stopped(self, *, timeout_s: float = 6.0) -> None:
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        while True:
            with self._condition:
                thread = self._reader_thread
                if thread is None or not thread.is_alive():
                    if thread is not None and not thread.is_alive():
                        self._reader_thread = None
                    return
            if thread is threading.current_thread():
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CameraError("Previous CCD frame reader is still stopping; please click Stop once more or wait briefly before starting again.", status_code=409)
            thread.join(timeout=min(0.25, remaining))

    def _start_frame_reader_locked(self, *, single_shot: bool = False) -> None:
        self._frame_bytes = None
        self._pending_agent_meta = None
        self._reader_stop_event.clear()
        self._acquiring = True
        self._last_error = None
        self._metadata = self._empty_metadata()
        self._metadata.update({
            "connected": True,
            "acquiring": True,
            "agent_acquiring": True,
            "single_shot": bool(single_shot),
            "warning": self._last_warning,
        })
        self._reader_thread = threading.Thread(target=self._run_frame_reader, name="CCDFrameProxy", daemon=True)
        self._reader_thread.start()
        self._condition.notify_all()

    def start(
        self,
        *,
        exposure_ms: float | None = None,
        gain: float | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        normalized_client_id = self._normalize_client_id(client_id)
        self._refresh_agent_status(timeout=3.0)
        with self._condition:
            if exposure_ms is not None:
                self.settings.exposure_ms = _coerce_exposure_ms(exposure_ms)
            if gain is not None:
                self.settings.gain = float(np.clip(gain, 0.0, 300.0))
            self._metadata["settings"] = asdict(self.settings)
            if not self._connected and not bool(self._metadata.get("agent_connected")):
                raise CameraError("Camera is not connected. Please click Connect first and wait until the camera state is CONNECTED before starting live acquisition.", status_code=409)
            self._add_active_client_locked(normalized_client_id)
            stopping_reader = self._reader_thread is not None and self._reader_thread.is_alive() and self._reader_stop_event.is_set()
        if stopping_reader:
            self._wait_for_reader_thread_stopped(timeout_s=float(os.getenv("CCD_AGENT_START_WAIT_FOR_READER_SECONDS", "6.0")))

        remote_status = self._refresh_agent_status(timeout=3.0)
        remote_already_acquiring = bool((remote_status or {}).get("acquiring"))
        if remote_already_acquiring:
            # Still send /start with this browser's client_id.  The updated CCD
            # Agent treats this as a cross-machine subscription registration and
            # does not reconfigure or restart hardware while it is already live.
            try:
                agent_status = self._http_json("POST", "/start", self._camera_payload(client_id=normalized_client_id), timeout=6.0)
                with self._condition:
                    self._last_warning = None
                    self._merge_agent_status_locked(agent_status)
            except CameraError as exc:
                with self._condition:
                    self._last_warning = str(exc)
                    self._metadata["warning"] = self._last_warning
                    self._discard_active_client_locked(normalized_client_id)
                    self._condition.notify_all()
                raise
        else:
            try:
                settings_timeout_s = float(os.getenv("CCD_AGENT_SETTINGS_TIMEOUT_SECONDS", "12.0"))
                agent_status = self._http_json("POST", "/settings", self._camera_payload(client_id=normalized_client_id), timeout=settings_timeout_s)
                with self._condition:
                    self._last_warning = None
                    self._merge_agent_status_locked(agent_status)
                agent_status = self._http_json("POST", "/start", self._camera_payload(client_id=normalized_client_id))
                with self._condition:
                    self._merge_agent_status_locked(agent_status)
            except CameraError:
                with self._condition:
                    self._discard_active_client_locked(normalized_client_id)
                    self._condition.notify_all()
                raise

        with self._condition:
            if not self.is_acquiring_locked():
                self._start_frame_reader_locked(single_shot=False)
        self._ensure_heartbeat_thread()
        return self.status()


    def single_shot(self, *, exposure_ms: float | None = None, gain: float | None = None) -> dict[str, Any]:
        with self._condition:
            if exposure_ms is not None:
                self.settings.exposure_ms = _coerce_exposure_ms(exposure_ms)
            if gain is not None:
                self.settings.gain = float(np.clip(gain, 0.0, 300.0))
            self._metadata["settings"] = asdict(self.settings)
            if not self._connected:
                raise CameraError("Camera is not connected. Please click Connect first and wait until the camera state is CONNECTED before taking a single shot.", status_code=409)
            if self.is_acquiring_locked():
                raise CameraError("Camera is already acquiring. Click Stop before taking a single shot.", status_code=409)
            stopping_reader = self._reader_thread is not None and self._reader_thread.is_alive() and self._reader_stop_event.is_set()
        if stopping_reader:
            self._wait_for_reader_thread_stopped(timeout_s=float(os.getenv("CCD_AGENT_START_WAIT_FOR_READER_SECONDS", "6.0")))

        settings_timeout_s = float(os.getenv("CCD_AGENT_SETTINGS_TIMEOUT_SECONDS", "12.0"))
        agent_status = self._http_json("POST", "/settings", self._camera_payload(), timeout=settings_timeout_s)
        with self._condition:
            self._last_warning = None
            self._merge_agent_status_locked(agent_status)

        # /single-shot starts a one-frame acquisition on the standalone agent and
        # returns immediately.  The backend frame reader then receives that single
        # frame through the normal agent WebSocket path, so the browser can display
        # it exactly like a live frame.
        agent_status = self._http_json("POST", "/single-shot", self._camera_payload(), timeout=6.0)
        with self._condition:
            self._merge_agent_status_locked(agent_status)
            self._start_frame_reader_locked(single_shot=True)
        self._ensure_heartbeat_thread()
        return self.status()

    def _stop_frame_reader_only(self, *, clear_agent_acquiring: bool = False) -> None:
        with self._condition:
            self._reader_stop_event.set()
            thread = self._reader_thread
            self._condition.notify_all()

        if thread and thread.is_alive() and thread is not threading.current_thread():
            reader_join_s = float(os.getenv("CCD_AGENT_STOP_READER_JOIN_SECONDS", "2.0"))
            thread.join(timeout=max(0.0, reader_join_s))

        with self._condition:
            if thread is not None and thread is self._reader_thread and not thread.is_alive():
                self._reader_thread = None
            self._acquiring = False
            self._pending_agent_meta = None
            self._metadata["local_acquiring"] = False
            self._metadata["acquiring"] = bool(self._metadata.get("agent_acquiring"))
            self._metadata["single_shot"] = False
            self._metadata["single_shot_done"] = False
            if clear_agent_acquiring:
                self._metadata["agent_acquiring"] = False
                self._metadata["acquiring"] = False
            self._condition.notify_all()

    def release_client(self, *, client_id: str | None = None) -> dict[str, Any]:
        """Release one browser/client subscription without forcing hardware stop.

        The standalone CCD Agent owns the cross-machine client count.  This method
        sends /stop with only this browser's client_id; the Agent keeps the camera
        acquiring until all live clients from all VIGAS backends have stopped or
        timed out.  The local frame proxy is closed only when no local browser
        clients remain in this VIGAS backend.
        """
        normalized_client_id = self._normalize_client_id(client_id)
        with self._condition:
            self._discard_active_client_locked(normalized_client_id)
            local_clients_remaining = len(self._active_client_ids)
            self._condition.notify_all()

        agent_status: dict[str, Any] | None = None
        if self._connected or self._metadata.get("agent_connected"):
            try:
                stop_timeout_s = float(os.getenv("CCD_AGENT_STOP_TIMEOUT_SECONDS", "8.0"))
                agent_status = self._http_json(
                    "POST",
                    "/stop",
                    self._camera_payload(client_id=normalized_client_id, include_active_clients=False),
                    timeout=stop_timeout_s,
                )
                with self._condition:
                    self._last_warning = None
                    self._merge_agent_status_locked(agent_status)
            except CameraError as exc:
                with self._condition:
                    self._last_warning = str(exc)
                    self._metadata["warning"] = self._last_warning
                    self._condition.notify_all()

        if local_clients_remaining <= 0:
            self._stop_frame_reader_only(clear_agent_acquiring=False)

        # Pull a fresh status so the local UI sees whether other machines are
        # still keeping the Agent alive.
        return self.status()

    def stop(self, *, client_id: str | None = None) -> dict[str, Any]:
        """Release this client or all local clients and stop the local proxy.

        With a client_id, Stop is viewer-scoped.  Without a client_id, it releases
        all currently known local clients; the Agent still decides whether the
        physical camera should stop based on its cross-machine client registry.
        """
        if client_id not in (None, ""):
            return self.release_client(client_id=client_id)

        with self._condition:
            clients_to_release = self._active_client_snapshot_locked() or [self._backend_client_id]
            self._active_client_ids.clear()
            self._condition.notify_all()

        last_status: dict[str, Any] | None = None
        for cid in clients_to_release:
            try:
                stop_timeout_s = float(os.getenv("CCD_AGENT_STOP_TIMEOUT_SECONDS", "8.0"))
                last_status = self._http_json("POST", "/stop", self._camera_payload(client_id=cid, include_active_clients=False), timeout=stop_timeout_s)
                with self._condition:
                    self._last_warning = None
                    self._merge_agent_status_locked(last_status)
            except CameraError as exc:
                with self._condition:
                    self._last_warning = str(exc)
                    self._metadata["warning"] = self._last_warning
                    self._condition.notify_all()

        self._stop_frame_reader_only(clear_agent_acquiring=False)
        return self.status()

    def is_acquiring_locked(self) -> bool:
        return self._reader_thread is not None and self._reader_thread.is_alive() and not self._reader_stop_event.is_set()

    def is_acquiring(self) -> bool:
        with self._condition:
            return self.is_acquiring_locked()

    def wait_for_frame(self, after_frame_id: int = -1, timeout: float = 1.0) -> tuple[dict[str, Any], bytes | None]:
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                has_new_frame = self._frame_bytes is not None and self._frame_id > after_frame_id
                if has_new_frame or not self.is_acquiring_locked():
                    return dict(self._metadata), self._frame_bytes if has_new_frame else None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return self.status(), None
                self._condition.wait(timeout=remaining)

    def _recv_exact(self, sock: socket.socket, nbytes: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < nbytes:
            chunk = sock.recv(nbytes - len(chunks))
            if not chunk:
                raise ConnectionError("WebSocket connection closed unexpectedly")
            chunks.extend(chunk)
        return bytes(chunks)

    def _connect_agent_websocket(self) -> socket.socket:
        url = self._make_frame_ws_url()
        parsed = urlparse(url)
        if parsed.scheme != "ws":
            raise CameraError(f"Unsupported CCD Agent frame WebSocket scheme: {parsed.scheme}", status_code=500)
        host = parsed.hostname or self._agent_host
        port = parsed.port or self._agent_port
        path = parsed.path or "/"
        if parsed.query:
            path += f"?{parsed.query}"
        sock = socket.create_connection((host, port), timeout=6.0)
        sock.settimeout(6.0)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        )
        sock.sendall(request.encode("ascii"))
        response = bytearray()
        while b"\r\n\r\n" not in response:
            chunk = sock.recv(4096)
            if not chunk:
                raise CameraError("CCD Agent closed the WebSocket during handshake", status_code=502)
            response.extend(chunk)
            if len(response) > 65536:
                raise CameraError("CCD Agent WebSocket handshake response is too large", status_code=502)
        header_text = response.decode("latin-1", errors="replace")
        status_line = header_text.split("\r\n", 1)[0]
        if " 101 " not in status_line:
            raise CameraError(f"CCD Agent WebSocket handshake failed: {status_line}", status_code=502)
        accept_expected = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
        if accept_expected not in header_text:
            raise CameraError("CCD Agent WebSocket handshake missing/invalid Sec-WebSocket-Accept", status_code=502)
        sock.settimeout(1.0)
        return sock

    def _send_client_ws_frame(self, sock: socket.socket, payload: bytes, opcode: int) -> None:
        mask = os.urandom(4)
        length = len(payload)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(0x80 | length)
        elif length <= 0xFFFF:
            header.append(0x80 | 126)
            header.extend(length.to_bytes(2, "big"))
        else:
            header.append(0x80 | 127)
            header.extend(length.to_bytes(8, "big"))
        masked = bytes(payload[i] ^ mask[i % 4] for i in range(length))
        sock.sendall(bytes(header))
        sock.sendall(mask)
        if masked:
            sock.sendall(masked)

    def _recv_ws_frame(self, sock: socket.socket) -> tuple[int, bytes] | None:
        try:
            first_two = self._recv_exact(sock, 2)
        except socket.timeout:
            return None
        first, second = first_two
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        if length == 126:
            length = int.from_bytes(self._recv_exact(sock, 2), "big")
        elif length == 127:
            length = int.from_bytes(self._recv_exact(sock, 8), "big")
        mask_key = self._recv_exact(sock, 4) if masked else b""
        payload = self._recv_exact(sock, length) if length else b""
        if masked:
            payload = bytes(payload[i] ^ mask_key[i % 4] for i in range(length))
        return opcode, payload

    def _run_frame_reader(self) -> None:
        sock: socket.socket | None = None
        try:
            sock = self._connect_agent_websocket()
            with self._condition:
                self._last_error = None
                self._metadata["agent_frame_stream"] = self._make_frame_ws_url()
                self._condition.notify_all()
            while not self._reader_stop_event.is_set():
                frame = self._recv_ws_frame(sock)
                if frame is None:
                    continue
                opcode, payload = frame
                if opcode == 0x8:  # close
                    break
                if opcode == 0x9:  # ping
                    try:
                        self._send_client_ws_frame(sock, payload, opcode=0xA)
                    except OSError:
                        break
                    continue
                if opcode == 0x1:
                    self._handle_agent_text_frame(payload)
                    continue
                if opcode == 0x2:
                    self._handle_agent_binary_frame(payload)
                    continue
        except Exception as exc:
            with self._condition:
                self._last_error = str(exc)
                self._metadata["error"] = self._last_error
                self._metadata["acquiring"] = False
                self._condition.notify_all()
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            with self._condition:
                self._acquiring = False
                self._metadata["local_acquiring"] = False
                # Do not clear agent_acquiring here.  This backend may merely be
                # closing its local proxy while another computer/browser still keeps
                # the physical EMCCD acquisition alive.  /status will refresh the
                # Agent's hardware state.
                self._metadata["acquiring"] = bool(self._metadata.get("agent_acquiring"))
                self._condition.notify_all()

    def _handle_agent_text_frame(self, payload: bytes) -> None:
        try:
            message = json.loads(payload.decode("utf-8"))
        except Exception:
            message = {"type": "agent_message", "text": payload.decode("utf-8", errors="replace")}
        if not isinstance(message, dict):
            message = {"type": "agent_message", "data": message}
        with self._condition:
            if message.get("type") in ("frame_meta", "metadata", "frame") or "width" in message or "height" in message:
                self._pending_agent_meta = dict(message)
            else:
                self._merge_agent_status_locked(message)
                self._metadata.update(message)
            self._condition.notify_all()

    def _handle_agent_binary_frame(self, payload: bytes) -> None:
        with self._condition:
            agent_meta = self._pending_agent_meta or {}
            self._pending_agent_meta = None
            self._frame_id = int(agent_meta.get("frame_id") or (self._frame_id + 1))
            width = int(agent_meta.get("width") or self.settings.width)
            height = int(agent_meta.get("height") or self.settings.height)
            dtype = str(agent_meta.get("dtype") or "uint16")
            expected_bytes = width * height * (2 if dtype == "uint16" else 1)
            meta = dict(agent_meta)
            is_single_shot = bool(meta.get("single_shot") or self._metadata.get("single_shot"))
            single_shot_done = bool(meta.get("single_shot_done") or is_single_shot)
            meta.update(
                {
                    "type": "frame_meta",
                    "backend": self.camera_id,
                    "camera_source": self.camera_id,
                    "connected": self._connected,
                    "available": self._available,
                    "camera_model": meta.get("camera_model") or self._metadata.get("camera_model"),
                    "camera_type": meta.get("camera_type") or self._metadata.get("camera_type"),
                    "sensor_size": meta.get("sensor_size") or [width, height],
                    "bit_depth": meta.get("bit_depth") or (16 if dtype == "uint16" else 8 if dtype == "uint8" else None),
                    "acquiring": not single_shot_done,
                    "single_shot": is_single_shot,
                    "single_shot_done": single_shot_done,
                    "frame_id": self._frame_id,
                    "timestamp": meta.get("timestamp") or datetime.now(timezone.utc).isoformat(),
                    "width": width,
                    "height": height,
                    "dtype": dtype,
                    "byte_order": meta.get("byte_order") or "little_endian",
                    "settings": asdict(self.settings),
                    "agent_host": self._agent_host,
                    "agent_port": self._agent_port,
                    "stream_mode": "backend_proxy",
                    "frontend_stream": "/ws/ccd",
                    "agent_frame_stream": self._make_frame_ws_url(),
                    "error": None,
                    "warning": self._last_warning,
                }
            )
            if len(payload) != expected_bytes:
                meta["warning"] = f"Agent frame byte count is {len(payload)}, expected {expected_bytes} for {width}×{height} {dtype}."
            self._metadata = meta
            self._frame_bytes = payload
            if is_single_shot:
                self._reader_stop_event.set()
            self._condition.notify_all()


ccd_camera = CCDAgentCamera()
