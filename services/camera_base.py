from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class CameraError(RuntimeError):
    """User-facing camera backend error."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class CameraBackend(ABC):
    """Common interface implemented by all CCD camera backends.

    The dashboard always receives frames from the VIGAS backend WebSocket
    (/ws/ccd). Real camera agents are connected by backend adapters, not by the
    browser directly.
    """

    camera_id: str
    label: str
    description: str

    @abstractmethod
    def descriptor(self) -> dict[str, Any]:
        """Return one source descriptor for the frontend source selector."""

    @abstractmethod
    def connect(
        self,
        *,
        agent_host: str | None = None,
        agent_port: int | None = None,
        exposure_ms: float | None = None,
        gain: float | None = None,
    ) -> dict[str, Any]:
        """Connect or initialize the camera without starting live acquisition."""

    @abstractmethod
    def disconnect(self) -> dict[str, Any]:
        """Disconnect the camera after stopping live acquisition if needed."""

    @abstractmethod
    def status(self) -> dict[str, Any]:
        """Return the current camera status and acquisition metadata."""

    @abstractmethod
    def update_settings(self, *, exposure_ms: float | None = None, gain: float | None = None) -> dict[str, Any]:
        """Update camera settings without necessarily starting acquisition."""

    @abstractmethod
    def start(self, *, exposure_ms: float | None = None, gain: float | None = None) -> dict[str, Any]:
        """Start live acquisition and return the updated status."""

    @abstractmethod
    def single_shot(self, *, exposure_ms: float | None = None, gain: float | None = None) -> dict[str, Any]:
        """Acquire one frame and return the updated status."""

    @abstractmethod
    def stop(self) -> dict[str, Any]:
        """Stop live or single-shot acquisition and return the updated status."""

    @abstractmethod
    def wait_for_frame(self, after_frame_id: int = -1, timeout: float = 1.0) -> tuple[dict[str, Any], bytes | None]:
        """Wait for the next frame after the given frame id."""

    @abstractmethod
    def is_acquiring(self) -> bool:
        """Return True while live acquisition is active."""
