from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np

from services.camera_base import CameraBackend, CameraError


def _coerce_exposure_ms(value: float) -> float:
    exposure_ms = float(value)
    if not math.isfinite(exposure_ms):
        raise ValueError("exposure_ms must be a finite numeric value")
    return max(exposure_ms, 1.0)


@dataclass
class FakeCameraSettings:
    width: int = 1024
    height: int = 1024
    min_period_s: float = 0.1
    readout_time_s: float = 0.0
    exposure_ms: float = 100.0
    gain: float = 0.0
    # Enable a high-spatial-frequency texture in FakeCamera frames.
    # This is useful for testing browser/CSS/WebGL down-sampling artifacts: when
    # the canvas is displayed at a non-native size, these near-Nyquist patterns
    # are intentionally prone to moire / speckled-looking aliasing.
    alias_artifact_test: bool = True
    alias_artifact_adu: float = 300.0


class FakeCamera(CameraBackend):
    camera_id = "fake"
    label = "FakeCamera"
    description = "Local simulated CCD source. Frames are generated inside the VIGAS backend and streamed to the frontend through /ws/ccd."

    """Local fake CCD source for frontend development.

    It generates a 1024 x 1024 uint16 raw frame while live acquisition is
    running. The frame period is max(0.1 s, exposure_ms / 1000 +
    readout_time_s). Each frame contains a drifting 2D Gaussian spot,
    background noise, hot pixels, and an optional high-frequency aliasing
    test texture that makes browser zoom/down-sampling artifacts easier to see.
    """

    def __init__(self) -> None:
        self.settings = FakeCameraSettings()
        self.default_agent_host = os.getenv("VIGAS_FAKE_CAMERA_HOST", "127.0.0.1")
        self.default_agent_port = int(os.getenv("VIGAS_CCD_WS_PORT", "20012"))
        self._agent_host = self.default_agent_host
        self._agent_port = self.default_agent_port
        self._connected = False
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._rng = np.random.default_rng()
        self._frame_id = 0
        self._frame_bytes: bytes | None = None
        self._metadata: dict[str, Any] = self._empty_metadata()
        self._x_grid, self._y_grid = self._make_grids(self.settings.width, self.settings.height)

    def _make_grids(self, width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
        y, x = np.indices((height, width), dtype=np.float32)
        return x, y

    def _frame_period_s_locked(self) -> float:
        return max(
            self.settings.min_period_s,
            self.settings.exposure_ms / 1000.0 + self.settings.readout_time_s,
        )

    def _empty_metadata(self) -> dict[str, Any]:
        settings = asdict(self.settings)
        return {
            "type": "status",
            "backend": "fake",
            "camera_source": "fake",
            "connected": self._connected,
            "available": True,
            "camera_model": "VIGAS FakeCamera",
            "camera_type": "Simulated CCD",
            "sensor_size": [self.settings.width, self.settings.height],
            "bit_depth": 16,
            "acquiring": False,
            "frame_id": self._frame_id,
            "timestamp": None,
            "width": self.settings.width,
            "height": self.settings.height,
            "dtype": "uint16",
            "byte_order": "little_endian",
            "period_s": self._frame_period_s_locked(),
            "fps_target": 1.0 / self._frame_period_s_locked(),
            "settings": settings,
            "agent_host": self._agent_host,
            "agent_port": self._agent_port,
            "stream_mode": "backend_proxy",
            "frontend_stream": "/ws/ccd",
            "agent_frame_stream": "internal_fake_camera",
            "temperature_c": -70.0,
            "min": None,
            "max": None,
            "spot_center_x": None,
            "spot_center_y": None,
        }

    def status(self) -> dict[str, Any]:
        with self._lock:
            acquiring = self.is_acquiring_locked()
            meta = dict(self._metadata)
            period_s = self._frame_period_s_locked()
            meta["type"] = "status"
            meta["connected"] = self._connected
            meta["available"] = True
            meta["camera_model"] = meta.get("camera_model") or "VIGAS FakeCamera"
            meta["camera_type"] = meta.get("camera_type") or "Simulated CCD"
            meta["sensor_size"] = [self.settings.width, self.settings.height]
            meta["bit_depth"] = 16
            meta["acquiring"] = acquiring
            meta["settings"] = asdict(self.settings)
            meta["period_s"] = period_s
            meta["fps_target"] = 1.0 / period_s
            meta["agent_host"] = self._agent_host
            meta["agent_port"] = self._agent_port
            meta["stream_mode"] = "backend_proxy"
            meta["frontend_stream"] = "/ws/ccd"
            meta["agent_frame_stream"] = "internal_fake_camera"
            return meta

    def descriptor(self) -> dict[str, Any]:
        return {
            "id": self.camera_id,
            "label": self.label,
            "description": self.description,
            "available": True,
            "connected": self._connected,
            "camera_model": "VIGAS FakeCamera",
            "camera_type": "Simulated CCD",
            "default_host": self.default_agent_host,
            "default_port": self.default_agent_port,
            "stream_mode": "backend_proxy",
            "fixed_agent_address": True,
        }

    def _is_loopback_alias(self, host: str) -> bool:
        return host.strip().lower() in {"127.0.0.1", "localhost", "::1"}

    def _validate_fixed_agent_address(self, agent_host: str | None, agent_port: int | None) -> None:
        """FakeCamera is not an external agent, so its address is fixed.

        The Agent host/port fields are still shown so the same UI can be used
        for FakeCamera and real CCD agents.  However, accepting arbitrary
        values here is misleading: it makes the UI look connected even when the
        requested FakeCamera address does not exist.  Therefore the local fake
        source only accepts its configured default address.
        """
        requested_host = self.default_agent_host if agent_host in (None, "") else str(agent_host).strip()
        requested_port = self.default_agent_port if agent_port in (None, "") else int(agent_port)

        host_matches = requested_host == self.default_agent_host
        if self._is_loopback_alias(self.default_agent_host) and self._is_loopback_alias(requested_host):
            host_matches = True

        if not host_matches or requested_port != self.default_agent_port:
            raise CameraError(
                "Cannot connect FakeCamera at the requested Agent host/port. "
                f"FakeCamera is a local VIGAS backend source fixed at "
                f"{self.default_agent_host}:{self.default_agent_port}. "
                "Use that address for FakeCamera, or select CCD Agent when connecting to an external camera agent.",
                status_code=400,
            )

    def connect(
        self,
        *,
        agent_host: str | None = None,
        agent_port: int | None = None,
        exposure_ms: float | None = None,
        gain: float | None = None,
    ) -> dict[str, Any]:
        self._validate_fixed_agent_address(agent_host, agent_port)
        self.update_settings(exposure_ms=exposure_ms, gain=gain)
        with self._condition:
            self._agent_host = self.default_agent_host
            self._agent_port = self.default_agent_port
            self._connected = True
            self._metadata["connected"] = True
            self._metadata["agent_host"] = self._agent_host
            self._metadata["agent_port"] = self._agent_port
            self._condition.notify_all()
            return self.status()

    def disconnect(self) -> dict[str, Any]:
        self.stop()
        with self._condition:
            self._connected = False
            self._metadata["connected"] = False
            self._condition.notify_all()
            return self.status()

    def is_acquiring_locked(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    def is_acquiring(self) -> bool:
        with self._lock:
            return self.is_acquiring_locked()

    def update_settings(self, *, exposure_ms: float | None = None, gain: float | None = None) -> dict[str, Any]:
        with self._lock:
            if exposure_ms is not None:
                self.settings.exposure_ms = _coerce_exposure_ms(exposure_ms)
            if gain is not None:
                self.settings.gain = float(np.clip(gain, 0.0, 300.0))
            period_s = self._frame_period_s_locked()
            self._metadata["settings"] = asdict(self.settings)
            self._metadata["period_s"] = period_s
            self._metadata["fps_target"] = 1.0 / period_s
            self._condition.notify_all()
            return self.status()

    def start(self, *, exposure_ms: float | None = None, gain: float | None = None) -> dict[str, Any]:
        with self._lock:
            if not self._connected:
                raise CameraError("Camera is not connected. Please click Connect first and wait until the camera state is CONNECTED before starting live acquisition.", status_code=409)
        self.update_settings(exposure_ms=exposure_ms, gain=gain)
        with self._lock:
            if self.is_acquiring_locked():
                return self.status()
            self._frame_id = 0
            self._frame_bytes = None
            self._metadata = self._empty_metadata()
            self._metadata["connected"] = True
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run, name="FakeCamera", daemon=True)
            self._thread.start()
            self._condition.notify_all()
            return self.status()

    def single_shot(self, *, exposure_ms: float | None = None, gain: float | None = None) -> dict[str, Any]:
        with self._lock:
            if not self._connected:
                raise CameraError("Camera is not connected. Please click Connect first and wait until the camera state is CONNECTED before taking a single shot.", status_code=409)
            if self.is_acquiring_locked():
                raise CameraError("Camera is already acquiring. Click Stop before taking a single shot.", status_code=409)
        self.update_settings(exposure_ms=exposure_ms, gain=gain)
        frame, meta = self._generate_frame()
        frame_bytes = frame.tobytes(order="C")
        with self._condition:
            self._frame_id += 1
            meta.update(
                {
                    "type": "frame_meta",
                    "backend": "fake",
                    "camera_source": "fake",
                    "connected": True,
                    "available": True,
                    "camera_model": "VIGAS FakeCamera",
                    "camera_type": "Simulated CCD",
                    "sensor_size": [self.settings.width, self.settings.height],
                    "bit_depth": 16,
                    "acquiring": False,
                    "single_shot": True,
                    "single_shot_done": True,
                    "frame_id": self._frame_id,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "width": self.settings.width,
                    "height": self.settings.height,
                    "dtype": "uint16",
                    "byte_order": "little_endian",
                    "period_s": self._frame_period_s_locked(),
                    "fps_target": None,
                    "settings": asdict(self.settings),
                    "agent_host": self._agent_host,
                    "agent_port": self._agent_port,
                    "stream_mode": "backend_proxy",
                    "frontend_stream": "/ws/ccd",
                    "agent_frame_stream": "internal_fake_camera",
                    "temperature_c": -70.0 + 0.12 * math.sin(self._frame_id * 0.02),
                }
            )
            self._metadata = meta
            self._frame_bytes = frame_bytes
            self._condition.notify_all()
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            self._condition.notify_all()
            thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=1.0)
        with self._lock:
            if thread is not None and thread is self._thread and not thread.is_alive():
                self._thread = None
            self._metadata["acquiring"] = False
            self._condition.notify_all()
            return self.status()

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

    def _run(self) -> None:
        next_time = time.monotonic()
        while not self._stop_event.is_set():
            frame, meta = self._generate_frame()
            frame_bytes = frame.tobytes(order="C")
            with self._condition:
                self._frame_id += 1
                meta.update(
                    {
                        "type": "frame_meta",
                        "backend": "fake",
                        "camera_source": "fake",
                        "connected": True,
                        "available": True,
                        "camera_model": "VIGAS FakeCamera",
                        "camera_type": "Simulated CCD",
                        "sensor_size": [self.settings.width, self.settings.height],
                        "bit_depth": 16,
                        "acquiring": True,
                        "frame_id": self._frame_id,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "width": self.settings.width,
                        "height": self.settings.height,
                        "dtype": "uint16",
                        "byte_order": "little_endian",
                        "period_s": self._frame_period_s_locked(),
                        "fps_target": 1.0 / self._frame_period_s_locked(),
                        "settings": asdict(self.settings),
                        "agent_host": self._agent_host,
                        "agent_port": self._agent_port,
                        "stream_mode": "backend_proxy",
                        "frontend_stream": "/ws/ccd",
                        "agent_frame_stream": "internal_fake_camera",
                        "temperature_c": -70.0 + 0.12 * math.sin(self._frame_id * 0.02),
                    }
                )
                self._metadata = meta
                self._frame_bytes = frame_bytes
                self._condition.notify_all()

            with self._lock:
                period_s = self._frame_period_s_locked()
            next_time += period_s
            now = time.monotonic()
            if next_time < now:
                next_time = now
            sleep_s = max(0.0, next_time - now)
            if self._stop_event.wait(timeout=sleep_s):
                break

        with self._condition:
            self._metadata["acquiring"] = False
            self._condition.notify_all()

    def _alias_artifact_pattern(self, width: int, height: int, frame_index: int, amplitude: float) -> np.ndarray:
        """Return a deterministic high-frequency pattern for zoom-artifact tests.

        The pattern deliberately contains components close to the pixel Nyquist
        limit: a one-pixel checkerboard, oblique fine fringes, and a weak dot
        lattice.  It is *not* a physically meaningful CCD noise model.  Its
        purpose is to make interpolation/down-sampling problems visible when the
        browser page is zoomed or the display canvas is shown at a CSS size that
        differs from the raw CCD size.
        """
        x = self._x_grid
        y = self._y_grid

        # 1-pixel alternating component.  This produces the strongest aliasing
        # when 1024 x 1024 raw pixels are displayed at non-integer CSS scales.
        checker = ((x.astype(np.int32) + y.astype(np.int32)) & 1).astype(np.float32) * 2.0 - 1.0

        # Slightly non-integer-period diagonal fringes.  The two components beat
        # against each other after browser interpolation, making moire bands.
        phase = frame_index * 0.07
        fringe_a = np.sin(2.0 * np.pi * (x / 2.17 + y / 2.41) + phase)
        fringe_b = np.sin(2.0 * np.pi * (x / 3.83 - y / 3.57) - 0.6 * phase)

        # A fine dot lattice.  The lattice is weak in the raw image, but can look
        # like clumps/speckles after down-sampling.
        dot_pitch = 9.0
        dot_sigma = 0.82
        dx = np.minimum(np.mod(x, dot_pitch), dot_pitch - np.mod(x, dot_pitch))
        dy = np.minimum(np.mod(y, dot_pitch), dot_pitch - np.mod(y, dot_pitch))
        dots = np.exp(-(dx * dx + dy * dy) / (2.0 * dot_sigma * dot_sigma)).astype(np.float32)
        dots -= float(dots.mean())

        pattern = 0.46 * checker + 0.30 * fringe_a.astype(np.float32) + 0.18 * fringe_b.astype(np.float32) + 0.55 * dots
        return (float(amplitude) * pattern).astype(np.float32)

    def _generate_frame(self) -> tuple[np.ndarray, dict[str, Any]]:
        with self._lock:
            width = self.settings.width
            height = self.settings.height
            exposure_ms = self.settings.exposure_ms
            gain = self.settings.gain
            frame_index = self._frame_id + 1
            x_grid = self._x_grid
            y_grid = self._y_grid

        # Smooth drift of the beam spot.
        cx = width / 2 + 120.0 * math.sin(frame_index * 0.035) + 28.0 * math.sin(frame_index * 0.13)
        cy = height / 2 + 95.0 * math.cos(frame_index * 0.028) + 21.0 * math.sin(frame_index * 0.09)
        sigma_x = 70.0 + 12.0 * math.sin(frame_index * 0.021)
        sigma_y = 58.0 + 9.0 * math.cos(frame_index * 0.018)

        exposure_scale = max(exposure_ms, 1.0) / 100.0
        gain_scale = 1.0 + max(gain, 0.0) / 80.0
        background = 240.0 + 15.0 * math.sin(frame_index * 0.017)
        amplitude = 2500.0 * exposure_scale * gain_scale

        dx2 = (x_grid - cx) ** 2 / (2.0 * sigma_x**2)
        dy2 = (y_grid - cy) ** 2 / (2.0 * sigma_y**2)
        spot = amplitude * np.exp(-(dx2 + dy2)).astype(np.float32)

        read_noise = 18.0 + 0.05 * gain
        frame = background + spot

        if self.settings.alias_artifact_test and self.settings.alias_artifact_adu > 0:
            frame += self._alias_artifact_pattern(width, height, frame_index, self.settings.alias_artifact_adu)

        frame += self._rng.normal(0.0, read_noise, size=(height, width)).astype(np.float32)

        # Sparse hot pixels, re-sampled every frame to make the live view obvious.
        hot_count = 64
        hot_x = self._rng.integers(0, width, size=hot_count)
        hot_y = self._rng.integers(0, height, size=hot_count)
        frame[hot_y, hot_x] = self._rng.uniform(48000, 65535, size=hot_count)

        frame = np.clip(frame, 0, 65535).astype(np.uint16)
        return frame, {
            "min": int(frame.min()),
            "max": int(frame.max()),
            "spot_center_x": float(cx),
            "spot_center_y": float(cy),
            "alias_artifact_test": bool(self.settings.alias_artifact_test),
            "alias_artifact_adu": float(self.settings.alias_artifact_adu),
        }


fake_camera = FakeCamera()
