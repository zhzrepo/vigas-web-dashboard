from __future__ import annotations

import os
import threading
from typing import Any

from services.camera_manager import camera_manager

# Viewer count is keyed by camera instance, not only source. This is important
# because multiple browser windows can choose the same source type (CCD Agent)
# while connecting to different physical camera agents.
_ACTIVE_VIEWERS_BY_INSTANCE: dict[str, int] = {}
_ACTIVE_VIEWERS_REVISION_BY_INSTANCE: dict[str, int] = {}
# At most one pending idle-stop timer is kept per camera instance. Without this
# guard, repeated status/start/stop calls while viewer_count == 0 can spawn many
# daemon threads that all wake up only to discover that a newer revision exists.
_IDLE_STOP_TIMERS_BY_INSTANCE: dict[str, tuple[threading.Timer, int]] = {}
_ACTIVE_VIEWERS_LOCK = threading.Lock()
IDLE_STOP_DELAY_S = float(os.getenv("VIGAS_CCD_IDLE_STOP_DELAY_S", "4.0"))


def camera_key(source: str | None = None, agent_host: str | None = None, agent_port: int | None = None) -> str:
    return camera_manager.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)


def viewer_snapshot(source: str | None = None, agent_host: str | None = None, agent_port: int | None = None) -> tuple[int, int, str]:
    key = camera_key(source, agent_host, agent_port)
    with _ACTIVE_VIEWERS_LOCK:
        return (
            _ACTIVE_VIEWERS_BY_INSTANCE.get(key, 0),
            _ACTIVE_VIEWERS_REVISION_BY_INSTANCE.get(key, 0),
            key,
        )


def all_viewer_counts_snapshot() -> dict[str, int]:
    with _ACTIVE_VIEWERS_LOCK:
        return dict(_ACTIVE_VIEWERS_BY_INSTANCE)


def schedule_idle_stop_if_needed(
    source: str | None = None,
    agent_host: str | None = None,
    agent_port: int | None = None,
    revision: int | None = None,
) -> None:
    key = camera_key(source, agent_host, agent_port)
    timer_ref: dict[str, threading.Timer] = {}

    def delayed_stop() -> None:
        try:
            with _ACTIVE_VIEWERS_LOCK:
                if (
                    _ACTIVE_VIEWERS_BY_INSTANCE.get(key, 0) != 0
                    or _ACTIVE_VIEWERS_REVISION_BY_INSTANCE.get(key, 0) != revision
                ):
                    return
            try:
                status = camera_manager.status(source=source, agent_host=agent_host, agent_port=agent_port)
                if status.get("acquiring"):
                    camera_manager.stop(source=source, agent_host=agent_host, agent_port=agent_port)
                    print(
                        f"CCD acquisition for camera instance '{key}' stopped automatically because no WebSocket viewers remain.",
                        flush=True,
                    )
            except Exception as exc:  # pragma: no cover - defensive runtime logging
                print(f"Failed to auto-stop idle CCD acquisition for camera instance '{key}': {exc}", flush=True)
        finally:
            with _ACTIVE_VIEWERS_LOCK:
                current = _IDLE_STOP_TIMERS_BY_INSTANCE.get(key)
                if current is not None and current[0] is timer_ref.get("timer"):
                    _IDLE_STOP_TIMERS_BY_INSTANCE.pop(key, None)

    with _ACTIVE_VIEWERS_LOCK:
        if revision is None:
            revision = _ACTIVE_VIEWERS_REVISION_BY_INSTANCE.get(key, 0)
        if _ACTIVE_VIEWERS_BY_INSTANCE.get(key, 0) != 0:
            return

        existing = _IDLE_STOP_TIMERS_BY_INSTANCE.get(key)
        if existing is not None:
            existing_timer, existing_revision = existing
            if existing_timer.is_alive() and existing_revision == revision:
                return
            existing_timer.cancel()

        timer = threading.Timer(max(0.0, IDLE_STOP_DELAY_S), delayed_stop)
        timer.name = f"CCDIdleAutoStop-{key}"
        timer.daemon = True
        timer_ref["timer"] = timer
        _IDLE_STOP_TIMERS_BY_INSTANCE[key] = (timer, revision)
        timer.start()


def register_viewer(source: str | None = None, agent_host: str | None = None, agent_port: int | None = None) -> int:
    key = camera_key(source, agent_host, agent_port)
    with _ACTIVE_VIEWERS_LOCK:
        pending_timer = _IDLE_STOP_TIMERS_BY_INSTANCE.pop(key, None)
        if pending_timer is not None:
            pending_timer[0].cancel()
        _ACTIVE_VIEWERS_BY_INSTANCE[key] = _ACTIVE_VIEWERS_BY_INSTANCE.get(key, 0) + 1
        _ACTIVE_VIEWERS_REVISION_BY_INSTANCE[key] = _ACTIVE_VIEWERS_REVISION_BY_INSTANCE.get(key, 0) + 1
        return _ACTIVE_VIEWERS_BY_INSTANCE[key]


def unregister_viewer(source: str | None = None, agent_host: str | None = None, agent_port: int | None = None) -> int:
    key = camera_key(source, agent_host, agent_port)
    with _ACTIVE_VIEWERS_LOCK:
        _ACTIVE_VIEWERS_BY_INSTANCE[key] = max(0, _ACTIVE_VIEWERS_BY_INSTANCE.get(key, 0) - 1)
        _ACTIVE_VIEWERS_REVISION_BY_INSTANCE[key] = _ACTIVE_VIEWERS_REVISION_BY_INSTANCE.get(key, 0) + 1
        count = _ACTIVE_VIEWERS_BY_INSTANCE[key]
        revision = _ACTIVE_VIEWERS_REVISION_BY_INSTANCE[key]
    if count == 0:
        schedule_idle_stop_if_needed(source, agent_host, agent_port, revision)
    return count


def debug_viewer_state_snapshot() -> dict[str, Any]:
    with _ACTIVE_VIEWERS_LOCK:
        timer_state = {
            key: {
                "idle_stop_timer_active": timer.is_alive(),
                "idle_stop_timer_revision": revision,
                "idle_stop_timer_name": getattr(timer, "name", None),
            }
            for key, (timer, revision) in _IDLE_STOP_TIMERS_BY_INSTANCE.items()
        }
        return {
            "active_viewers_by_instance": dict(_ACTIVE_VIEWERS_BY_INSTANCE),
            "viewer_revision_by_instance": dict(_ACTIVE_VIEWERS_REVISION_BY_INSTANCE),
            "idle_stop_timers_by_instance": timer_state,
        }
