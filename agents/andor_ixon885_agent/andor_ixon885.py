from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np

from andor_sdk2 import AndorSDK2, AndorSDKError, DRV_ACQUIRING, DRV_IDLE


def _coerce_exposure_ms(value: float) -> float:
    exposure_ms = float(value)
    if not math.isfinite(exposure_ms):
        raise ValueError("exposure_ms must be a finite numeric value")
    return max(exposure_ms, 1.0)


TRIGGER_MODE_CODES = {
    "internal": 0,
    "external": 1,
    "external_start": 6,
    "external_exposure": 7,
    "software": 10,
}


@dataclass
class AndorCameraSettings:
    width: int = 1004
    height: int = 1002
    exposure_ms: float = 100.0
    gain: float = 0.0
    hbin: int = 1
    vbin: int = 1
    trigger_mode: str = "internal"
    target_temperature_c: int | None = -70
    cooler: bool = True
    em_gain_mode: int | None = None


class AndorIXon885Camera:
    """Andor iXon 885 camera implementation for the VIGAS CCD Agent.

    The class owns exactly one SDK acquisition thread.  HTTP request handlers
    update/control the camera, while WebSocket handlers only read the latest
    frame through wait_for_frame().
    """

    camera_model = "Andor iXon 885"
    camera_type = "EMCCD"

    def __init__(self, *, sdk_library: str | None = None, driver_dir: str = "") -> None:
        self.sdk_library = sdk_library or os.getenv("ANDOR_SDK2_LIBRARY", "atmcd64d.dll")
        self.driver_dir = driver_dir or os.getenv("ANDOR_DRIVER_DIR", "")
        self.settings = AndorCameraSettings()
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._sdk: AndorSDK2 | None = None
        self._connected = False
        self._available = True
        self._acquiring = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._frame_id = 0
        self._frame_bytes: bytes | None = None
        self._last_error: str | None = None
        self._last_warning: str | None = None
        self._temperature_c: float | None = None
        self._temperature_status: str | None = None
        self._last_frame_time = 0.0
        self._metadata: dict[str, Any] = self._empty_metadata()

    def _empty_metadata(self) -> dict[str, Any]:
        return {
            "type": "status",
            "backend": "andor_ixon885_agent",
            "camera_source": "andor_ixon885_agent",
            "connected": self._connected,
            "available": self._available,
            "camera_model": self.camera_model,
            "camera_type": self.camera_type,
            "sensor_size": [self.settings.width, self.settings.height],
            "bit_depth": 16,
            "acquiring": self._acquiring,
            "frame_id": self._frame_id,
            "timestamp": None,
            "width": self.settings.width,
            "height": self.settings.height,
            "dtype": "uint16",
            "byte_order": "little_endian",
            "settings": asdict(self.settings),
            "exposure_ms": self.settings.exposure_ms,
            "gain": self.settings.gain,
            "emccd_gain": int(round(self.settings.gain)),
            "temperature_c": self._temperature_c,
            "target_temperature_c": self.settings.target_temperature_c,
            "cooling": self.settings.cooler,
            "temperature_status": self._temperature_status,
            "trigger_mode": self.settings.trigger_mode,
            "error": self._last_error,
            "warning": self._last_warning,
        }

    def _sdk_required(self) -> AndorSDK2:
        if self._sdk is None:
            raise RuntimeError("Andor SDK is not initialized")
        return self._sdk

    def _wait_for_acquisition_thread_stopped(self, *, timeout_s: float | None = None) -> None:
        """Wait for the old acquisition thread before applying live settings.

        Exposure and EM gain updates often require a short acquisition restart.
        If the SDK wait call takes longer than the normal stop() join timeout,
        immediately calling start() can fail with "Previous acquisition thread is
        still stopping" and leave live view stopped.  This helper gives the old
        thread a bounded extra grace period during /settings restarts.
        """
        timeout = float(os.getenv("ANDOR_SETTINGS_RESTART_WAIT_SECONDS", "8.0")) if timeout_s is None else float(timeout_s)
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            with self._condition:
                thread = self._thread
                if thread is None or not thread.is_alive():
                    if thread is not None and not thread.is_alive():
                        self._thread = None
                    return
            if thread is threading.current_thread():
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    "Previous acquisition thread did not exit after settings-update stop; "
                    "try again after it exits, or increase ANDOR_SETTINGS_RESTART_WAIT_SECONDS."
                )
            thread.join(timeout=min(0.25, remaining))

    def _apply_payload_settings_locked(self, payload: dict[str, Any] | None) -> None:
        payload = payload or {}
        nested = payload.get("settings") if isinstance(payload.get("settings"), dict) else {}

        exposure_ms = payload.get("exposure_ms", nested.get("exposure_ms"))
        gain = payload.get("gain", nested.get("gain"))
        hbin = payload.get("hbin", nested.get("hbin"))
        vbin = payload.get("vbin", nested.get("vbin"))
        trigger_mode = payload.get("trigger_mode", nested.get("trigger_mode"))
        target_temperature_c = payload.get("target_temperature_c", payload.get("temperature_c", nested.get("target_temperature_c")))
        cooler = payload.get("cooler", nested.get("cooler"))
        em_gain_mode = payload.get("em_gain_mode", nested.get("em_gain_mode"))

        if exposure_ms not in (None, ""):
            self.settings.exposure_ms = _coerce_exposure_ms(exposure_ms)
        if gain not in (None, ""):
            self.settings.gain = float(np.clip(float(gain), 0.0, 300.0))
        if hbin not in (None, ""):
            self.settings.hbin = max(1, int(hbin))
        if vbin not in (None, ""):
            self.settings.vbin = max(1, int(vbin))
        if trigger_mode not in (None, ""):
            trigger_mode = str(trigger_mode).strip().lower()
            if trigger_mode not in TRIGGER_MODE_CODES:
                raise ValueError(f"Unsupported trigger_mode '{trigger_mode}'. Valid values: {', '.join(TRIGGER_MODE_CODES)}")
            self.settings.trigger_mode = trigger_mode
        if target_temperature_c not in (None, ""):
            self.settings.target_temperature_c = int(target_temperature_c)
        if cooler not in (None, ""):
            if isinstance(cooler, str):
                self.settings.cooler = cooler.strip().lower() not in {"0", "false", "off", "no"}
            else:
                self.settings.cooler = bool(cooler)
        if em_gain_mode not in (None, ""):
            self.settings.em_gain_mode = int(em_gain_mode)

    def _apply_sdk_settings_locked(self) -> None:
        sdk = self._sdk_required()
        sdk.set_read_mode_image()
        sdk.set_acquisition_mode_run_till_abort()
        sdk.set_trigger_mode(TRIGGER_MODE_CODES[self.settings.trigger_mode])
        sdk.set_exposure_time(self.settings.exposure_ms / 1000.0)
        sdk.set_image(
            hbin=self.settings.hbin,
            vbin=self.settings.vbin,
            hstart=1,
            hend=self.settings.width,
            vstart=1,
            vend=self.settings.height,
        )
        if self.settings.em_gain_mode is not None:
            try:
                sdk.set_em_gain_mode_if_available(self.settings.em_gain_mode)
            except AndorSDKError as exc:
                self._last_warning = str(exc)
        sdk.set_emccd_gain(int(round(self.settings.gain)))
        if self.settings.target_temperature_c is not None:
            try:
                sdk.set_temperature(self.settings.target_temperature_c)
            except AndorSDKError as exc:
                # Temperature setup is best-effort.  A transient temperature
                # query/range error must not prevent live acquisition.
                self._last_warning = f"SetTemperature warning ignored; live acquisition can continue: {exc}"
        try:
            if self.settings.cooler:
                sdk.cooler_on()
            else:
                sdk.cooler_off()
        except AndorSDKError as exc:
            self._last_warning = f"Cooler state warning ignored; live acquisition can continue: {exc}"
        self._refresh_temperature_locked(raise_on_error=False)

    def _refresh_temperature_locked(self, *, raise_on_error: bool = False) -> None:
        if not self._connected or self._sdk is None:
            return
        try:
            reading = self._sdk.get_temperature()
            self._temperature_c = reading.temperature_c
            self._temperature_status = reading.status
        except Exception as exc:
            if raise_on_error:
                raise
            self._last_warning = f"Temperature read failed: {exc}"

    def connect(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._condition:
            if self._connected:
                if self.is_acquiring_locked():
                    # /connect must be idempotent.  After the VIGAS backend is
                    # restarted, the CCD Agent can still be streaming from the
                    # previous backend session.  In that state Andor SDK2 rejects
                    # calls such as SetExposureTime with DRV_ACQUIRING.  Treat
                    # /connect as joining the existing camera session and leave
                    # hardware settings untouched until /settings or /stop is
                    # requested explicitly.
                    self._last_warning = (
                        "Camera is already acquiring; /connect joined the existing acquisition "
                        "without reapplying exposure/gain. Stop live before changing hardware settings."
                    )
                    self._metadata = self._empty_metadata()
                    self._metadata["connected"] = True
                    self._metadata["acquiring"] = True
                    self._metadata["warning"] = self._last_warning
                    self._refresh_temperature_locked(raise_on_error=False)
                    self._condition.notify_all()
                    return self.status()

                self._apply_payload_settings_locked(payload)
                self._apply_sdk_settings_locked()
                self._metadata = self._empty_metadata()
                self._metadata["connected"] = True
                self._condition.notify_all()
                return self.status()

            self._apply_payload_settings_locked(payload)
            self._sdk = AndorSDK2(self.sdk_library)
            self._sdk.initialize(self.driver_dir)
            width, height = self._sdk.get_detector()
            self.settings.width = int(width)
            self.settings.height = int(height)
            self._connected = True
            self._available = True
            self._last_error = None
            self._last_warning = None
            self._apply_sdk_settings_locked()
            self._metadata = self._empty_metadata()
            self._metadata["connected"] = True
            self._condition.notify_all()
            return self.status()

    def disconnect(self) -> dict[str, Any]:
        """Stop live acquisition and release the SDK handle without changing cooler state.

        Releasing the camera should not implicitly turn the cooler off. Cooler
        shutdown is a separate, explicit equipment-state decision handled by
        cooler_off() or the agent-exit configuration.
        """
        self.stop()
        with self._condition:
            sdk = self._sdk
        if sdk is not None:
            try:
                try:
                    sdk.free_internal_memory()
                except Exception as exc:
                    with self._condition:
                        self._last_warning = f"FreeInternalMemory warning: {exc}"
                sdk.shutdown()
            finally:
                with self._condition:
                    if self._sdk is sdk:
                        self._sdk = None
        with self._condition:
            self._connected = False
            self._acquiring = False
            self._frame_bytes = None
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            return self.status()

    def cooler_off(self) -> dict[str, Any]:
        """Explicitly turn off the camera cooler, normally after stop()."""
        with self._condition:
            sdk = self._sdk if self._connected else None
        if sdk is not None:
            sdk.cooler_off()
        with self._condition:
            self.settings.cooler = False
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            return self.status()

    def settings_update(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        restart = False
        stopping_thread = False
        with self._condition:
            restart = self.is_acquiring_locked()
            stopping_thread = self._thread is not None and self._thread.is_alive() and self._stop_event.is_set()
        if restart:
            self.stop()
            self._wait_for_acquisition_thread_stopped()
        elif stopping_thread:
            self._wait_for_acquisition_thread_stopped(
                timeout_s=float(os.getenv("ANDOR_START_WAIT_FOR_STOP_SECONDS", "15.0"))
            )
        with self._condition:
            self._apply_payload_settings_locked(payload)
            if self._connected:
                self._apply_sdk_settings_locked()
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            status = self.status()
        if restart:
            return self.start({})
        return status

    def start(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._condition:
            if not self._connected:
                raise RuntimeError("Camera is not connected")
            stopping_thread = self._thread is not None and self._thread.is_alive() and self._stop_event.is_set()
            if self._thread is not None and self._thread.is_alive() and not stopping_thread:
                # Start is idempotent while the camera is already acquiring.
                # Do not apply payload settings here because SDK2 rejects live
                # exposure/gain changes with DRV_ACQUIRING.
                return self.status()
        if stopping_thread:
            self._wait_for_acquisition_thread_stopped(
                timeout_s=float(os.getenv("ANDOR_START_WAIT_FOR_STOP_SECONDS", "15.0"))
            )
        with self._condition:
            if self._thread is not None and self._thread.is_alive():
                if self._stop_event.is_set():
                    self._last_warning = "Previous acquisition thread is still stopping; start was not sent yet."
                    self._metadata["warning"] = self._last_warning
                    self._condition.notify_all()
                    return self.status()
                return self.status()
            self._apply_payload_settings_locked(payload)
            self._apply_sdk_settings_locked()
            # Keep frame_id monotonic across start/stop/restart cycles.  Existing
            # WebSocket viewers use after_frame_id to wait for the next frame; if
            # /settings restarts acquisition and frame_id is reset to 0, those
            # viewers can appear frozen until the counter catches up again.
            self._frame_bytes = None
            self._stop_event.clear()
            self._acquiring = True
            self._last_error = None
            self._metadata = self._empty_metadata()
            self._metadata["connected"] = True
            self._metadata["acquiring"] = True
            self._sdk_required().start_acquisition()
            self._thread = threading.Thread(target=self._acquisition_loop, name="AndorIXon885Acquisition", daemon=True)
            self._thread.start()
            self._condition.notify_all()
            return self.status()

    def single_shot(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._condition:
            if not self._connected:
                raise RuntimeError("Camera is not connected")
            stopping_thread = self._thread is not None and self._thread.is_alive() and self._stop_event.is_set()
            if self._thread is not None and self._thread.is_alive() and not stopping_thread:
                raise RuntimeError("Camera is already acquiring. Stop the current acquisition before taking a single shot.")
        if stopping_thread:
            self._wait_for_acquisition_thread_stopped(
                timeout_s=float(os.getenv("ANDOR_START_WAIT_FOR_STOP_SECONDS", "15.0"))
            )
        with self._condition:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("Previous acquisition thread is still stopping; try again after it exits.")
            self._apply_payload_settings_locked(payload)
            self._apply_sdk_settings_locked()
            self._frame_bytes = None
            self._stop_event.clear()
            self._acquiring = True
            self._last_error = None
            self._metadata = self._empty_metadata()
            self._metadata["connected"] = True
            self._metadata["acquiring"] = True
            self._metadata["single_shot"] = True
            self._sdk_required().start_acquisition()
            self._thread = threading.Thread(target=self._single_shot_loop, name="AndorIXon885SingleShot", daemon=True)
            self._thread.start()
            self._condition.notify_all()
            return self.status()

    def stop(self) -> dict[str, Any]:
        """Stop live acquisition.

        AbortAcquisition is issued before joining the acquisition thread so a
        thread blocked in WaitForAcquisitionTimeOut can wake up promptly.
        """
        with self._condition:
            self._stop_event.set()
            thread = self._thread
            sdk = self._sdk if self._connected else None
            self._condition.notify_all()

        abort_warning: str | None = None
        if sdk is not None:
            try:
                sdk.abort_acquisition()
            except Exception as exc:
                abort_warning = f"AbortAcquisition warning: {exc}"

        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)

        join_warning: str | None = None
        if thread and thread.is_alive():
            join_warning = "Acquisition thread did not exit within 2.0 s after AbortAcquisition."

        with self._condition:
            if abort_warning:
                self._last_warning = abort_warning
            if join_warning:
                self._last_warning = join_warning if self._last_warning is None else f"{self._last_warning}; {join_warning}"
            if thread is not None and thread is self._thread and not thread.is_alive():
                self._thread = None
            self._acquiring = False
            self._metadata["acquiring"] = False
            self._metadata["warning"] = self._last_warning
            self._condition.notify_all()
            return self.status()

    def is_acquiring_locked(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    def set_warning(self, message: str | None) -> None:
        with self._condition:
            self._last_warning = message
            self._metadata["warning"] = message
            self._condition.notify_all()

    def is_acquiring(self) -> bool:
        with self._condition:
            return self.is_acquiring_locked()

    def status(self) -> dict[str, Any]:
        with self._condition:
            self._refresh_temperature_locked(raise_on_error=False)
            meta = dict(self._metadata)
            meta.update(
                {
                    "type": "status",
                    "backend": "andor_ixon885_agent",
                    "camera_source": "andor_ixon885_agent",
                    "connected": self._connected,
                    "available": self._available,
                    "camera_model": self.camera_model,
                    "camera_type": self.camera_type,
                    "sensor_size": [self.settings.width, self.settings.height],
                    "bit_depth": 16,
                    "acquiring": self.is_acquiring_locked(),
                    "frame_id": self._frame_id,
                    "width": self.settings.width,
                    "height": self.settings.height,
                    "dtype": "uint16",
                    "byte_order": "little_endian",
                    "settings": asdict(self.settings),
                    "exposure_ms": self.settings.exposure_ms,
                    "gain": self.settings.gain,
                    "emccd_gain": int(round(self.settings.gain)),
                    "temperature_c": self._temperature_c,
                    "target_temperature_c": self.settings.target_temperature_c,
                    "cooling": self.settings.cooler,
                    "temperature_status": self._temperature_status,
                    "trigger_mode": self.settings.trigger_mode,
                    "error": self._last_error,
                    "warning": self._last_warning,
                }
            )
            return meta

    def wait_for_frame(self, *, after_frame_id: int = -1, timeout: float = 1.0) -> tuple[dict[str, Any], bytes | None]:
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                has_new_frame = self._frame_bytes is not None and self._frame_id > after_frame_id
                if has_new_frame:
                    return dict(self._metadata), self._frame_bytes
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return self.status(), None
                self._condition.wait(timeout=remaining)

    def _acquisition_loop(self) -> None:
        try:
            sdk = self._sdk_required()
            while not self._stop_event.is_set():
                got_frame = sdk.wait_for_acquisition_timeout(max(100, min(1000, int(self.settings.exposure_ms + 1000))))
                if not got_frame:
                    continue
                width = self.settings.width
                height = self.settings.height
                n_pixels = int(width * height)
                raw_buffer = sdk.get_most_recent_image16(n_pixels)
                frame = np.ctypeslib.as_array(raw_buffer).copy().reshape((height, width))
                frame_bytes = frame.astype("<u2", copy=False).tobytes(order="C")
                now = datetime.now(timezone.utc).isoformat()
                with self._condition:
                    self._frame_id += 1
                    self._last_frame_time = time.monotonic()
                    if self._frame_id % 10 == 0:
                        self._refresh_temperature_locked(raise_on_error=False)
                    self._metadata = self._frame_metadata_locked(now)
                    self._frame_bytes = frame_bytes
                    self._condition.notify_all()
        except Exception as exc:
            with self._condition:
                self._last_error = str(exc)
                self._acquiring = False
                self._metadata["error"] = self._last_error
                self._metadata["acquiring"] = False
                self._condition.notify_all()
        finally:
            with self._condition:
                self._acquiring = False
                self._metadata["acquiring"] = False
                self._condition.notify_all()

    def _single_shot_loop(self) -> None:
        try:
            sdk = self._sdk_required()
            while not self._stop_event.is_set():
                got_frame = sdk.wait_for_acquisition_timeout(max(100, min(1000, int(self.settings.exposure_ms + 1000))))
                if not got_frame:
                    continue
                if self._stop_event.is_set():
                    break
                width = self.settings.width
                height = self.settings.height
                n_pixels = int(width * height)
                raw_buffer = sdk.get_most_recent_image16(n_pixels)
                frame = np.ctypeslib.as_array(raw_buffer).copy().reshape((height, width))
                frame_bytes = frame.astype("<u2", copy=False).tobytes(order="C")
                now = datetime.now(timezone.utc).isoformat()
                with self._condition:
                    self._frame_id += 1
                    self._last_frame_time = time.monotonic()
                    self._refresh_temperature_locked(raise_on_error=False)
                    self._metadata = self._frame_metadata_locked(now)
                    self._metadata["single_shot"] = True
                    self._metadata["single_shot_done"] = True
                    self._frame_bytes = frame_bytes
                    self._condition.notify_all()
                break
        except Exception as exc:
            with self._condition:
                self._last_error = str(exc)
                self._acquiring = False
                self._metadata["error"] = self._last_error
                self._metadata["acquiring"] = False
                self._condition.notify_all()
        finally:
            try:
                sdk = self._sdk
                if sdk is not None:
                    sdk.abort_acquisition()
            except Exception as exc:
                with self._condition:
                    self._last_warning = f"AbortAcquisition warning after single shot: {exc}"
                    self._metadata["warning"] = self._last_warning
            with self._condition:
                self._acquiring = False
                self._metadata["acquiring"] = False
                if self._thread is threading.current_thread():
                    self._thread = None
                self._condition.notify_all()

    def _frame_metadata_locked(self, timestamp: str) -> dict[str, Any]:
        meta = self._empty_metadata()
        meta.update(
            {
                "type": "frame_meta",
                "connected": self._connected,
                "acquiring": True,
                "frame_id": self._frame_id,
                "timestamp": timestamp,
                "period_s": None,
                "fps_target": None,
            }
        )
        return meta


class SimulatedAndorIXon885Camera(AndorIXon885Camera):
    """Simulation fallback for testing the agent protocol without hardware."""

    def __init__(self) -> None:
        super().__init__(sdk_library="SIMULATED")
        self._rng = np.random.default_rng()
        y, x = np.indices((self.settings.height, self.settings.width), dtype=np.float32)
        self._x_grid = x
        self._y_grid = y

    def connect(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._condition:
            self._apply_payload_settings_locked(payload)
            self.settings.width = int(os.getenv("ANDOR_SIM_WIDTH", self.settings.width))
            self.settings.height = int(os.getenv("ANDOR_SIM_HEIGHT", self.settings.height))
            y, x = np.indices((self.settings.height, self.settings.width), dtype=np.float32)
            self._x_grid = x
            self._y_grid = y
            self._connected = True
            self._available = True
            self._temperature_c = float(self.settings.target_temperature_c or -70)
            self._temperature_status = "simulated"
            self._last_error = None
            self._last_warning = "Simulation mode: no Andor SDK/hardware is used."
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            return self.status()

    def disconnect(self) -> dict[str, Any]:
        self.stop()
        with self._condition:
            self._connected = False
            self._acquiring = False
            self._frame_bytes = None
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            return self.status()

    def settings_update(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        restart = self.is_acquiring()
        with self._condition:
            stopping_thread = self._thread is not None and self._thread.is_alive() and self._stop_event.is_set()
        if restart:
            self.stop()
            self._wait_for_acquisition_thread_stopped()
        elif stopping_thread:
            self._wait_for_acquisition_thread_stopped(
                timeout_s=float(os.getenv("ANDOR_START_WAIT_FOR_STOP_SECONDS", "15.0"))
            )
        with self._condition:
            self._apply_payload_settings_locked(payload)
            y, x = np.indices((self.settings.height, self.settings.width), dtype=np.float32)
            self._x_grid = x
            self._y_grid = y
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            status = self.status()
        if restart:
            return self.start({})
        return status

    def start(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._condition:
            if not self._connected:
                raise RuntimeError("Camera is not connected")
            stopping_thread = self._thread is not None and self._thread.is_alive() and self._stop_event.is_set()
            if self._thread is not None and self._thread.is_alive() and not stopping_thread:
                return self.status()
        if stopping_thread:
            self._wait_for_acquisition_thread_stopped(
                timeout_s=float(os.getenv("ANDOR_START_WAIT_FOR_STOP_SECONDS", "15.0"))
            )
        with self._condition:
            if self._thread is not None and self._thread.is_alive():
                if self._stop_event.is_set():
                    self._last_warning = "Previous simulated acquisition thread is still stopping; start was not sent yet."
                    self._metadata["warning"] = self._last_warning
                    self._condition.notify_all()
                    return self.status()
                return self.status()
            self._apply_payload_settings_locked(payload)
            # Keep frame_id monotonic across start/stop/restart cycles.  Existing
            # WebSocket viewers use after_frame_id to wait for the next frame; if
            # /settings restarts acquisition and frame_id is reset to 0, those
            # viewers can appear frozen until the counter catches up again.
            self._frame_bytes = None
            self._stop_event.clear()
            self._acquiring = True
            self._last_error = None
            self._metadata = self._empty_metadata()
            self._metadata["connected"] = True
            self._metadata["acquiring"] = True
            self._thread = threading.Thread(target=self._simulation_loop, name="SimulatedAndorIXon885", daemon=True)
            self._thread.start()
            self._condition.notify_all()
            return self.status()

    def single_shot(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._condition:
            if not self._connected:
                raise RuntimeError("Camera is not connected")
            if self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set():
                raise RuntimeError("Camera is already acquiring. Stop the current acquisition before taking a single shot.")
            stopping_thread = self._thread is not None and self._thread.is_alive() and self._stop_event.is_set()
        if stopping_thread:
            self._wait_for_acquisition_thread_stopped(
                timeout_s=float(os.getenv("ANDOR_START_WAIT_FOR_STOP_SECONDS", "15.0"))
            )
        with self._condition:
            self._apply_payload_settings_locked(payload)
        frame = self._generate_simulated_frame()
        frame_bytes = frame.astype("<u2", copy=False).tobytes(order="C")
        now = datetime.now(timezone.utc).isoformat()
        with self._condition:
            self._frame_id += 1
            self._temperature_c = float((self.settings.target_temperature_c or -70) + 0.15 * math.sin(self._frame_id * 0.04))
            self._temperature_status = "simulated"
            self._metadata = self._frame_metadata_locked(now)
            self._metadata["warning"] = self._last_warning
            self._metadata["acquiring"] = False
            self._metadata["single_shot"] = True
            self._metadata["single_shot_done"] = True
            self._frame_bytes = frame_bytes
            self._acquiring = False
            self._condition.notify_all()
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._condition:
            self._stop_event.set()
            thread = self._thread
            self._condition.notify_all()
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._condition:
            if thread is not None and thread is self._thread and not thread.is_alive():
                self._thread = None
            self._acquiring = False
            self._metadata["acquiring"] = False
            self._condition.notify_all()
            return self.status()

    def _simulation_loop(self) -> None:
        next_time = time.monotonic()
        try:
            while not self._stop_event.is_set():
                frame = self._generate_simulated_frame()
                frame_bytes = frame.astype("<u2", copy=False).tobytes(order="C")
                now = datetime.now(timezone.utc).isoformat()
                with self._condition:
                    self._frame_id += 1
                    self._temperature_c = float((self.settings.target_temperature_c or -70) + 0.15 * math.sin(self._frame_id * 0.04))
                    self._temperature_status = "simulated"
                    self._metadata = self._frame_metadata_locked(now)
                    self._metadata["warning"] = self._last_warning
                    self._frame_bytes = frame_bytes
                    self._condition.notify_all()
                period_s = max(0.05, self.settings.exposure_ms / 1000.0)
                next_time += period_s
                now_monotonic = time.monotonic()
                if next_time < now_monotonic:
                    next_time = now_monotonic
                if self._stop_event.wait(max(0.0, next_time - now_monotonic)):
                    break
        finally:
            with self._condition:
                self._acquiring = False
                self._metadata["acquiring"] = False
                self._condition.notify_all()

    def _generate_simulated_frame(self) -> np.ndarray:
        with self._condition:
            width = self.settings.width
            height = self.settings.height
            exposure_scale = max(self.settings.exposure_ms, 1.0) / 100.0
            gain_scale = 1.0 + max(self.settings.gain, 0.0) / 80.0
            frame_index = self._frame_id + 1
            x_grid = self._x_grid
            y_grid = self._y_grid
        cx = width * (0.5 + 0.12 * math.sin(frame_index * 0.035))
        cy = height * (0.5 + 0.10 * math.cos(frame_index * 0.029))
        sigma = max(8.0, min(width, height) * 0.045)
        spot = 2600.0 * exposure_scale * gain_scale * np.exp(-((x_grid - cx) ** 2 + (y_grid - cy) ** 2) / (2.0 * sigma**2))
        background = 120.0 + 0.015 * x_grid + 0.01 * y_grid
        noise = self._rng.normal(0.0, 18.0 + 0.05 * max(self.settings.gain, 0.0), size=(height, width))
        frame = background + spot + noise
        hot_count = max(1, int(width * height * 1e-5))
        flat = frame.ravel()
        hot_idx = self._rng.integers(0, flat.size, size=hot_count)
        flat[hot_idx] += self._rng.uniform(2000, 12000, size=hot_count)
        return np.clip(frame, 0, 65535).astype(np.uint16)
