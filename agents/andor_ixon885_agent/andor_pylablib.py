from __future__ import annotations

"""pylablib-based Andor SDK2 adapter for the VIGAS CCD Agent.

The shield-room EMCCD control script found on the camera computer uses
pylablib and points pylablib's SDK2 search path at ``C:\\Program Files\\Andor
SOLIS``.  This adapter mirrors that working connection path while keeping the
same HTTP/WebSocket protocol used by the VIGAS frontend/backend.
"""

import os
import threading
from datetime import datetime, timezone
from typing import Any

import numpy as np

from andor_ixon885 import AndorIXon885Camera, TRIGGER_MODE_CODES


class PylablibAndorIXon885Camera(AndorIXon885Camera):
    """Andor iXon 885 camera implementation using pylablib's SDK2 wrapper."""

    def __init__(self, *, sdk2_path: str | None = None, camera_index: int | None = None) -> None:
        super().__init__(sdk_library="PYLABLIB")
        self.sdk2_path = (
            sdk2_path
            or os.getenv("ANDOR_SDK2_PATH")
            or os.getenv("ANDOR_SDK2_DIR")
            or os.getenv("PYLABLIB_ANDOR_SDK2_PATH")
            or os.getenv("ANDOR_DRIVER_DIR")
            or r"C:\Program Files\Andor SOLIS"
        )
        self.camera_index = int(os.getenv("ANDOR_CAMERA_INDEX", str(0 if camera_index is None else camera_index)))
        self.fan_mode = os.getenv("ANDOR_FAN_MODE", "full")
        self.default_preamp = int(os.getenv("ANDOR_PREAMP_INDEX", "0"))
        self.acquisition_mode = os.getenv("ANDOR_PYLABLIB_ACQ_MODE", "sequence")
        self.sequence_nframes = int(os.getenv("ANDOR_PYLABLIB_NFRAMES", "20"))
        # Some SDK2/pylablib installations intermittently fail while querying
        # the valid temperature range during camera initialization.  Temperature
        # control is useful, but it must not prevent live acquisition.
        self.init_temperature_in_constructor = os.getenv(
            "ANDOR_PYLABLIB_INIT_TEMPERATURE_IN_CONSTRUCTOR", "0"
        ).strip().lower() in {"1", "true", "yes", "on"}

    def _sdk_required_pylablib(self) -> Any:
        if self._sdk is None:
            raise RuntimeError("pylablib Andor camera is not initialized")
        return self._sdk

    def _load_pylablib_camera_class(self) -> Any:
        try:
            import pylablib as pll
            from pylablib.devices import Andor
        except Exception as exc:  # pragma: no cover - depends on camera PC environment
            raise RuntimeError(
                "pylablib is required for the default Andor camera backend. "
                "Install it with `python -m pip install -r requirements.txt`, "
                "or set ANDOR_CAMERA_BACKEND=ctypes to use the legacy ctypes backend."
            ) from exc

        if self.sdk2_path:
            pll.par["devices/dlls/andor_sdk2"] = self.sdk2_path
        return Andor.AndorSDK2Camera

    def _update_detector_size_from_camera_locked(self) -> None:
        cam = self._sdk_required_pylablib()
        candidates = []
        for name in ("get_detector_size", "get_frame_shape"):
            func = getattr(cam, name, None)
            if callable(func):
                try:
                    value = func()
                    if isinstance(value, (tuple, list)) and len(value) >= 2:
                        candidates.append((name, int(value[0]), int(value[1])))
                except Exception as exc:
                    self._last_warning = f"{name} warning: {exc}"
        if candidates:
            name, a, b = candidates[0]
            if name == "get_frame_shape":
                # frame shape is conventionally (height, width)
                self.settings.height = int(a)
                self.settings.width = int(b)
            else:
                self.settings.width = int(a)
                self.settings.height = int(b)

    def _call_optional(self, method_names: tuple[str, ...], *args: Any, warn_name: str | None = None, **kwargs: Any) -> bool:
        cam = self._sdk_required_pylablib()
        for name in method_names:
            func = getattr(cam, name, None)
            if callable(func):
                try:
                    func(*args, **kwargs)
                    return True
                except TypeError:
                    # Try the next known alias/signature.
                    continue
                except Exception as exc:
                    self._last_warning = f"{warn_name or name} warning: {exc}"
                    return False
        return False


    def _temperature_warning(self, operation: str, exc: Exception) -> None:
        self._last_warning = f"{operation} warning ignored; live acquisition can continue: {exc}"

    def _set_temperature_if_possible_locked(self) -> None:
        if self.settings.target_temperature_c is None:
            return
        cam = self._sdk_required_pylablib()
        try:
            cam.set_temperature(int(self.settings.target_temperature_c))
        except Exception as exc:
            # pylablib may raise here if the SDK call used to obtain the allowed
            # temperature range transiently fails (often displayed as
            # "failed/faild to get temperature range").  Treat this as a warning
            # instead of aborting /connect or /start.
            self._temperature_warning("set_temperature", exc)

    def _open_pylablib_camera(self, CameraClass: Any, target: int) -> Any:
        """Open the camera without making temperature setup fatal.

        The previous code passed ``temperature=target`` to pylablib's constructor.
        On the shield-room computer this can fail while pylablib queries the
        temperature range, leaving the agent connected but unable to start live
        acquisition.  Open the camera first, then apply temperature/cooler state
        with best-effort warnings.  An opt-in environment variable preserves the
        old behavior for machines where it is known to be stable.
        """
        attempts: list[dict[str, Any]] = []
        if self.init_temperature_in_constructor:
            attempts.append({"idx": self.camera_index, "temperature": target, "fan_mode": self.fan_mode, "amp_mode": None})
        attempts.extend(
            [
                {"idx": self.camera_index, "fan_mode": self.fan_mode, "amp_mode": None},
                {"idx": self.camera_index, "amp_mode": None},
                {"idx": self.camera_index},
            ]
        )

        last_exc: Exception | None = None
        for kwargs in attempts:
            try:
                return CameraClass(**kwargs)
            except TypeError as exc:
                last_exc = exc
                continue
            except Exception as exc:
                last_exc = exc
                # Only fall back when the failed attempt included nonessential
                # constructor configuration.  If bare idx fails, the camera really
                # cannot be opened and the exception should propagate.
                if set(kwargs) <= {"idx"}:
                    raise
                self._last_warning = f"Camera open warning with {sorted(k for k in kwargs if k != 'idx')}: {exc}"
                continue
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("No pylablib camera constructor attempt was made")

    def _set_cooler_state(self, enabled: bool) -> None:
        cam = self._sdk_required_pylablib()
        direct_name = "cooler_on" if enabled else "cooler_off"
        direct = getattr(cam, direct_name, None)
        if callable(direct):
            try:
                direct()
                return
            except Exception as exc:
                self._last_warning = f"{direct_name} warning: {exc}"
        setter = getattr(cam, "set_cooler", None)
        if callable(setter):
            try:
                setter(bool(enabled))
                return
            except Exception as exc:
                self._last_warning = f"set_cooler warning: {exc}"

    def _apply_sdk_settings_locked(self) -> None:
        cam = self._sdk_required_pylablib()

        # Match the known working shield-room script: set amp mode, open shutter,
        # set exposure and temperature through pylablib.
        try:
            cam.set_amp_mode(channel=None, oamp=None, hsspeed=None, preamp=self.default_preamp)
        except Exception as exc:
            self._last_warning = f"set_amp_mode warning: {exc}"

        try:
            cam.setup_shutter("open")
        except Exception as exc:
            self._last_warning = f"setup_shutter(open) warning: {exc}"

        self._set_temperature_if_possible_locked()

        self._set_cooler_state(bool(self.settings.cooler))

        cam.set_exposure(float(self.settings.exposure_ms) / 1000.0)

        if self.settings.gain not in (None, ""):
            gain_value = int(round(float(self.settings.gain)))
            self._call_optional(("set_em_gain", "set_EMCCD_gain", "set_emccd_gain"), gain_value, warn_name="set_em_gain")

        trigger_mode = self.settings.trigger_mode
        trigger_set = self._call_optional(("set_trigger_mode",), trigger_mode, warn_name="set_trigger_mode")
        if not trigger_set and trigger_mode in TRIGGER_MODE_CODES:
            self._call_optional(("set_trigger_mode",), TRIGGER_MODE_CODES[trigger_mode], warn_name="set_trigger_mode")

        # Some pylablib builds support ROI/binning through set_roi.  If not, the
        # camera simply stays at the full sensor size, which is the normal VIGAS
        # live-view mode.
        if self.settings.hbin > 1 or self.settings.vbin > 1:
            try:
                cam.set_roi(hbin=int(self.settings.hbin), vbin=int(self.settings.vbin))
            except Exception as exc:
                self._last_warning = f"set_roi/binning warning: {exc}"

        self._refresh_temperature_locked(raise_on_error=False)

    def _refresh_temperature_locked(self, *, raise_on_error: bool = False) -> None:
        if not self._connected or self._sdk is None:
            return
        try:
            cam = self._sdk_required_pylablib()
            reading = None
            if hasattr(cam, "get_temperature"):
                reading = cam.get_temperature()
            if isinstance(reading, (tuple, list)) and reading:
                self._temperature_c = float(reading[0]) if reading[0] is not None else None
                if len(reading) > 1:
                    self._temperature_status = str(reading[1])
            elif reading is not None:
                self._temperature_c = float(reading)
            status_func = getattr(cam, "get_temperature_status", None)
            if callable(status_func):
                try:
                    self._temperature_status = str(status_func())
                except Exception:
                    pass
            if self._temperature_status is None:
                self._temperature_status = "unknown"
        except Exception as exc:
            if raise_on_error:
                raise
            self._last_warning = f"Temperature read failed: {exc}"

    def connect(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._condition:
            if self._connected:
                if self.is_acquiring_locked():
                    # /connect is allowed to be called by a newly restarted VIGAS
                    # backend while this agent is still acquiring.  Join the
                    # existing acquisition and do not reconfigure the camera;
                    # live exposure/gain changes can fail in SDK2/pylablib.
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

        CameraClass = self._load_pylablib_camera_class()
        target = self.settings.target_temperature_c if self.settings.target_temperature_c is not None else -60
        cam = self._open_pylablib_camera(CameraClass, int(target))

        with self._condition:
            self._sdk = cam
            self._connected = True
            self._available = True
            self._last_error = None
            self._last_warning = None
            self._update_detector_size_from_camera_locked()
            self._apply_sdk_settings_locked()
            self._metadata = self._empty_metadata()
            self._metadata["connected"] = True
            self._condition.notify_all()
            return self.status()

    def disconnect(self) -> dict[str, Any]:
        self.stop()
        with self._condition:
            cam = self._sdk if self._connected else None
        if cam is not None:
            try:
                try:
                    cam.setup_shutter("closed")
                except Exception as exc:
                    with self._condition:
                        self._last_warning = f"setup_shutter(closed) warning: {exc}"
                cam.close()
            finally:
                with self._condition:
                    if self._sdk is cam:
                        self._sdk = None
        with self._condition:
            self._connected = False
            self._acquiring = False
            self._frame_bytes = None
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            return self.status()

    def cooler_off(self) -> dict[str, Any]:
        with self._condition:
            cam = self._sdk if self._connected else None
        if cam is not None:
            self._set_cooler_state(False)
        with self._condition:
            self.settings.cooler = False
            self._metadata = self._empty_metadata()
            self._condition.notify_all()
            return self.status()

    def start(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._condition:
            if not self._connected:
                raise RuntimeError("Camera is not connected")
            stopping_thread = self._thread is not None and self._thread.is_alive() and self._stop_event.is_set()
            if self._thread is not None and self._thread.is_alive() and not stopping_thread:
                # Already acquiring: treat /start as idempotent and leave
                # hardware settings untouched.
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
            # Keep frame_id monotonic across start/stop/restart cycles.  The
            # live WebSocket handler waits for frames newer than the last one it
            # sent; resetting to 0 during a /settings restart makes the image
            # look frozen until the counter catches up to the previous value.
            self._frame_bytes = None
            self._stop_event.clear()
            self._acquiring = True
            self._last_error = None
            self._metadata = self._empty_metadata()
            self._metadata["connected"] = True
            self._metadata["acquiring"] = True
            cam = self._sdk_required_pylablib()
            cam.setup_acquisition(mode=self.acquisition_mode, nframes=max(1, int(self.sequence_nframes)))
            cam.start_acquisition()
            self._thread = threading.Thread(target=self._acquisition_loop, name="PylablibAndorIXon885Acquisition", daemon=True)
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
            cam = self._sdk_required_pylablib()
            cam.setup_acquisition(mode=self.acquisition_mode, nframes=1)
            cam.start_acquisition()
            self._thread = threading.Thread(target=self._single_shot_loop, name="PylablibAndorIXon885SingleShot", daemon=True)
            self._thread.start()
            self._condition.notify_all()
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._condition:
            self._stop_event.set()
            thread = self._thread
            cam = self._sdk if self._connected else None
            self._condition.notify_all()

        stop_warning: str | None = None
        if cam is not None:
            try:
                cam.stop_acquisition()
            except Exception as exc:
                stop_warning = f"stop_acquisition warning: {exc}"

        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)

        join_warning: str | None = None
        if thread and thread.is_alive():
            join_warning = "Acquisition thread did not exit within 2.0 s after stop_acquisition."

        with self._condition:
            if stop_warning:
                self._last_warning = stop_warning
            if join_warning:
                self._last_warning = join_warning if self._last_warning is None else f"{self._last_warning}; {join_warning}"
            if thread is not None and thread is self._thread and not thread.is_alive():
                self._thread = None
            self._acquiring = False
            self._metadata["acquiring"] = False
            self._metadata["warning"] = self._last_warning
            self._condition.notify_all()
            return self.status()

    def _wait_for_pylablib_frame(self, cam: Any) -> bool:
        # Use short polling instead of one exposure-long wait.  This lets Stop
        # interrupt long exposures promptly even on pylablib/SDK builds where
        # stop_acquisition() does not immediately unblock wait_for_frame().
        timeout_s = max(0.2, min(1.0, float(self.settings.exposure_ms) / 1000.0 + 1.0))
        try:
            cam.wait_for_frame(timeout=timeout_s)
            return True
        except TypeError:
            cam.wait_for_frame()
            return True
        except Exception as exc:
            if self._stop_event.is_set():
                return False
            text = f"{exc.__class__.__name__}: {exc}".lower()
            if "timeout" in text or "timed out" in text:
                return False
            raise

    def _single_shot_loop(self) -> None:
        try:
            cam = self._sdk_required_pylablib()
            while not self._stop_event.is_set():
                got_frame = self._wait_for_pylablib_frame(cam)
                if self._stop_event.is_set():
                    break
                if not got_frame:
                    continue
                frame = cam.read_oldest_image()
                if frame is None:
                    continue
                frame_arr = np.asarray(frame)
                if frame_arr.ndim > 2:
                    frame_arr = np.squeeze(frame_arr)
                if frame_arr.ndim != 2:
                    raise RuntimeError(f"Unexpected Andor frame shape from pylablib: {frame_arr.shape}")
                height, width = map(int, frame_arr.shape)
                frame_u16 = np.clip(frame_arr, 0, 65535).astype("<u2", copy=False)
                frame_bytes = frame_u16.tobytes(order="C")
                now = datetime.now(timezone.utc).isoformat()
                with self._condition:
                    self.settings.width = width
                    self.settings.height = height
                    self._frame_id += 1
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
                cam = self._sdk
                if cam is not None:
                    cam.stop_acquisition()
            except Exception as exc:
                with self._condition:
                    self._last_warning = f"stop_acquisition warning after single shot: {exc}"
                    self._metadata["warning"] = self._last_warning
            with self._condition:
                self._acquiring = False
                self._metadata["acquiring"] = False
                if self._thread is threading.current_thread():
                    self._thread = None
                self._condition.notify_all()

    def _acquisition_loop(self) -> None:
        try:
            cam = self._sdk_required_pylablib()
            while not self._stop_event.is_set():
                got_frame = self._wait_for_pylablib_frame(cam)
                if self._stop_event.is_set():
                    break
                if not got_frame:
                    continue
                frame = cam.read_oldest_image()
                if frame is None:
                    continue
                frame_arr = np.asarray(frame)
                if frame_arr.ndim > 2:
                    frame_arr = np.squeeze(frame_arr)
                if frame_arr.ndim != 2:
                    raise RuntimeError(f"Unexpected Andor frame shape from pylablib: {frame_arr.shape}")
                height, width = map(int, frame_arr.shape)
                frame_u16 = np.clip(frame_arr, 0, 65535).astype("<u2", copy=False)
                frame_bytes = frame_u16.tobytes(order="C")
                now = datetime.now(timezone.utc).isoformat()
                with self._condition:
                    self.settings.width = width
                    self.settings.height = height
                    self._frame_id += 1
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
