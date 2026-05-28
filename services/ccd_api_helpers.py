from __future__ import annotations

import time
from typing import Any, Mapping

from services.camera_manager import camera_manager
from services.ccd_viewer_state import (
    IDLE_STOP_DELAY_S,
    all_viewer_counts_snapshot,
    camera_key,
    debug_viewer_state_snapshot,
    viewer_snapshot,
)
from services.ccd_ws_state import runtime_info, ws_server_debug_state


def normalize_source(source: str | None = None) -> str:
    return camera_manager.normalize_source(source)


def read_agent_config(mapping: Mapping[str, Any]) -> tuple[str | None, int | None]:
    agent_host = mapping.get("agent_host")
    agent_port = mapping.get("agent_port")
    host_value = None if agent_host in (None, "") else str(agent_host).strip()
    if host_value == "":
        host_value = None
    try:
        port_value = None if agent_port in (None, "") else int(agent_port)
    except (TypeError, ValueError):
        raise ValueError("agent_port must be an integer")
    if port_value is not None and (port_value <= 0 or port_value > 65535):
        raise ValueError("agent_port must be between 1 and 65535")
    return host_value, port_value


def read_client_id(mapping: Mapping[str, Any]) -> str | None:
    client_id = mapping.get("client_id") or mapping.get("ccd_client_id") or mapping.get("window_id")
    if client_id in (None, ""):
        return None
    value = str(client_id).strip()
    return value or None


def ws_config(source: str | None = None, agent_host: str | None = None, agent_port: int | None = None) -> dict[str, Any]:
    source_id = normalize_source(source)
    active_viewers, _, key = viewer_snapshot(source_id, agent_host, agent_port)
    analysis_state = camera_manager.analysis_state(source=source_id, agent_host=agent_host, agent_port=agent_port)
    ws_runtime = runtime_info()
    return {
        **ws_runtime,
        "source": source_id,
        "camera_instance_key": key,
        "active_viewers": active_viewers,
        "active_viewers_by_instance": all_viewer_counts_snapshot(),
        # Compatibility alias; no longer sufficient for multi-agent use.
        "active_viewers_by_source": all_viewer_counts_snapshot(),
        "idle_stop_delay_s": IDLE_STOP_DELAY_S,
        "analyze_count": analysis_state.get("analyze_count", 0),
        "auto_count": analysis_state.get("auto_count", 0),
        "tracking_count": analysis_state.get("tracking_count", 0),
        "analyze_enabled": analysis_state.get("analyze_enabled", False),
    }


def with_ws_info(
    payload: dict[str, Any],
    source: str | None = None,
    agent_host: str | None = None,
    agent_port: int | None = None,
) -> dict[str, Any]:
    payload = dict(payload)
    source_id = normalize_source(source or payload.get("camera_source") or payload.get("selected_source") or payload.get("backend"))
    host, port = camera_manager.normalize_agent_address(
        source=source_id,
        agent_host=agent_host if agent_host not in (None, "") else payload.get("agent_host"),
        agent_port=agent_port if agent_port not in (None, "") else payload.get("agent_port"),
    )
    key = camera_key(source_id, host, port)
    payload["ws"] = ws_config(source_id, host, port)
    payload["selected_source"] = source_id
    payload["active_source"] = source_id
    payload["camera_source"] = source_id
    payload["agent_host"] = host
    payload["agent_port"] = port
    payload["camera_instance_key"] = key
    return payload


def read_camera_settings(payload: dict[str, Any]) -> tuple[float | None, float | None]:
    exposure_ms = payload.get("exposure_ms")
    gain = payload.get("gain")
    try:
        exposure_value = None if exposure_ms in (None, "") else float(exposure_ms)
        gain_value = None if gain in (None, "") else float(gain)
    except (TypeError, ValueError):
        raise ValueError("exposure_ms and gain must be numeric values")
    return exposure_value, gain_value


def apply_analysis_settings(payload: dict[str, Any]) -> None:
    source = payload.get("camera_source") or payload.get("selected_source")
    agent_host, agent_port = read_agent_config(payload)
    client_id = read_client_id(payload)
    analysis = payload.get("analysis")
    if isinstance(analysis, dict):
        if client_id and "client_id" not in analysis:
            analysis = dict(analysis)
            analysis["client_id"] = client_id
        camera_manager.update_analysis_settings(
            source=source,
            agent_host=agent_host,
            agent_port=agent_port,
            analysis=analysis,
            client_id=client_id,
        )


def ccd_debug_state_payload() -> dict[str, Any]:
    manager_state = camera_manager.debug_state()
    viewer_state = debug_viewer_state_snapshot()
    active_viewers = viewer_state["active_viewers_by_instance"]
    revisions = viewer_state["viewer_revision_by_instance"]
    timers = viewer_state["idle_stop_timers_by_instance"]

    instances_by_key = {entry.get("key"): entry for entry in manager_state.get("camera_instances", [])}
    all_keys = sorted(set(instances_by_key) | set(active_viewers) | set(revisions) | set(timers))
    merged_instances: list[dict[str, Any]] = []
    for key in all_keys:
        if key in (None, ""):
            continue
        entry = dict(instances_by_key.get(key) or {"key": key, "has_camera_object": False})
        entry["viewer_count"] = active_viewers.get(key, 0)
        entry["viewer_revision"] = revisions.get(key, 0)
        timer_entry = timers.get(key, {})
        entry["idle_stop_timer_active"] = bool(timer_entry.get("idle_stop_timer_active", False))
        entry["idle_stop_timer_revision"] = timer_entry.get("idle_stop_timer_revision")
        entry["idle_stop_timer_name"] = timer_entry.get("idle_stop_timer_name")
        merged_instances.append(entry)

    manager_state["camera_instances"] = merged_instances
    manager_state["viewer_state"] = viewer_state
    manager_state["ws_server"] = ws_server_debug_state()
    manager_state["idle_stop_delay_s"] = IDLE_STOP_DELAY_S
    manager_state["generated_at_unix_s"] = time.time()
    return manager_state
