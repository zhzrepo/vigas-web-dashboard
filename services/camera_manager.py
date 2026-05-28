from __future__ import annotations

import threading
from dataclasses import replace
from typing import Any

from services.camera_base import CameraBackend, CameraError
from services.ccd_analysis import CCDAnalysisConfig, analyze_ccd_frame, update_analysis_config
from services.ccd_camera import CCDAgentCamera, ccd_camera
from services.fake_camera import fake_camera


class CameraManager:
    """Registry for independent CCD camera instances.

    Two different concepts are deliberately separated:

    - camera source: the backend type selected in the UI, e.g. ``fake`` or
      ``ccd_agent``.
    - camera instance: one physical/logical detector endpoint.  For external
      CCD agents this is ``camera_source + agent_host + agent_port``.  This
      allows two browser windows to select the same source type while driving
      different CCD agents independently.

    Frontend Start/Stop Live is a viewer-level action.  Hardware acquisition is
    per camera instance and is stopped automatically only after the last
    WebSocket viewer for that same instance disconnects.

    Backend frame analysis is also per camera instance, but it is enabled by
    browser-window interest counters.  Each active window can independently
    request auto-scale and/or spot tracking; the camera frame is parsed and
    histogrammed only once per frame/revision, then the analyzed metadata and
    binary frame bytes are shared by all WebSocket clients for that camera.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._source_templates: dict[str, CameraBackend] = {
            fake_camera.camera_id: fake_camera,
            ccd_camera.camera_id: ccd_camera,
        }
        # Runtime camera objects keyed by camera instance key.  FakeCamera is a
        # local singleton; CCD Agent instances are created lazily per host/port.
        self._cameras_by_key: dict[str, CameraBackend] = {}
        self._default_source = fake_camera.camera_id
        self._analysis_config_by_key: dict[str, CCDAnalysisConfig] = {}
        # Per browser-window analysis state.  The aggregate analyze_count is the
        # sum of enabled features: auto counts as 1, tracking counts as 1.  Thus
        # one window with both enabled contributes 2, and disabling either feature
        # decrements only that feature.
        self._analysis_clients_by_key: dict[str, dict[str, dict[str, bool]]] = {}
        self._analysis_revision_by_key: dict[str, int] = {}
        # Cached analyzed payload keyed by camera instance.  Tuple layout:
        # (frame_id, analysis_revision, analyzed_meta, frame_bytes)
        self._analyzed_frame_cache_by_key: dict[str, tuple[int, int, dict[str, Any], bytes]] = {}
        self._frame_analysis_locks_by_key: dict[str, threading.Lock] = {}

    def sources(self) -> dict[str, Any]:
        with self._lock:
            return {
                "default": self._default_source,
                # Compatibility alias only; source selection is local to the
                # browser window and no longer means a backend-global source.
                "active": self._default_source,
                "sources": [camera.descriptor() for camera in self._source_templates.values()],
            }

    def get_source_template(self, source: str | None = None) -> CameraBackend:
        with self._lock:
            source_id = source or self._default_source
            camera = self._source_templates.get(source_id)
            if camera is None:
                raise CameraError(f"Unsupported camera source: {source_id}", status_code=400)
            return camera

    def normalize_source(self, source: str | None = None) -> str:
        return self.get_source_template(source).camera_id

    def default_agent_address(self, source: str | None = None) -> tuple[str | None, int | None]:
        camera = self.get_source_template(source)
        host = getattr(camera, "default_agent_host", None)
        port = getattr(camera, "default_agent_port", None)
        return host, int(port) if port not in (None, "") else None

    def normalize_agent_address(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
    ) -> tuple[str | None, int | None]:
        source_id = self.normalize_source(source)
        default_host, default_port = self.default_agent_address(source_id)
        host = default_host if agent_host in (None, "") else str(agent_host).strip()
        port = default_port if agent_port in (None, "") else int(agent_port)
        if host == "":
            host = default_host
        if port is not None and (int(port) <= 0 or int(port) > 65535):
            raise CameraError("Agent port must be between 1 and 65535", status_code=400)
        return host, int(port) if port is not None else None

    def camera_key(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
    ) -> str:
        source_id = self.normalize_source(source)
        host, port = self.normalize_agent_address(source=source_id, agent_host=agent_host, agent_port=agent_port)
        if source_id == fake_camera.camera_id:
            # FakeCamera is a local singleton; keep its key stable even if a
            # status request arrives before the UI default address is filled.
            host, port = self.normalize_agent_address(source=source_id)
        return f"{source_id}@{host or '-'}:{port or '-'}"

    def get_camera(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
    ) -> CameraBackend:
        source_id = self.normalize_source(source)
        key = self.camera_key(source=source_id, agent_host=agent_host, agent_port=agent_port)
        with self._lock:
            camera = self._cameras_by_key.get(key)
            if camera is not None:
                return camera

            if source_id == fake_camera.camera_id:
                camera = fake_camera
            elif source_id == ccd_camera.camera_id:
                host, port = self.normalize_agent_address(source=source_id, agent_host=agent_host, agent_port=agent_port)
                camera = CCDAgentCamera(agent_host=host, agent_port=port)
            else:  # defensive; normalize_source should have caught this.
                raise CameraError(f"Unsupported camera source: {source_id}", status_code=400)

            self._cameras_by_key[key] = camera
            self._analysis_config_by_key.setdefault(key, CCDAnalysisConfig())
            self._analysis_revision_by_key.setdefault(key, 0)
            self._analysis_clients_by_key.setdefault(key, {})
            self._frame_analysis_locks_by_key.setdefault(key, threading.Lock())
            return camera

    def _analysis_counts_locked(self, key: str) -> tuple[int, int, int]:
        clients = self._analysis_clients_by_key.get(key, {})
        auto_count = sum(1 for state in clients.values() if state.get("auto", False))
        tracking_count = sum(1 for state in clients.values() if state.get("tracking", False))
        return auto_count, tracking_count, auto_count + tracking_count

    def _analysis_state_snapshot_by_key_locked(self, key: str) -> dict[str, Any]:
        config = self._analysis_config_by_key.get(key, CCDAnalysisConfig())
        auto_count, tracking_count, analyze_count = self._analysis_counts_locked(key)
        revision = self._analysis_revision_by_key.get(key, 0)
        return {
            "config": config,
            "revision": revision,
            "auto_count": auto_count,
            "tracking_count": tracking_count,
            "analyze_count": analyze_count,
            "analyze_enabled": analyze_count > 0,
        }

    def _analysis_state_snapshot(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
    ) -> dict[str, Any]:
        key = self.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)
        with self._lock:
            return dict(self._analysis_state_snapshot_by_key_locked(key))

    def _set_analysis_client_state_locked(
        self,
        key: str,
        *,
        client_id: str,
        auto_enabled: bool,
        tracking_enabled: bool,
        client_active: bool,
    ) -> bool:
        clients = self._analysis_clients_by_key.setdefault(key, {})
        previous = dict(clients.get(client_id, {"auto": False, "tracking": False}))
        if client_active and (auto_enabled or tracking_enabled):
            clients[client_id] = {"auto": bool(auto_enabled), "tracking": bool(tracking_enabled)}
        else:
            clients.pop(client_id, None)
        current = dict(clients.get(client_id, {"auto": False, "tracking": False}))
        return previous != current

    def _refresh_aggregate_analysis_config_locked(self, key: str, base_config: CCDAnalysisConfig) -> CCDAnalysisConfig:
        auto_count, tracking_count, _ = self._analysis_counts_locked(key)
        aggregate = replace(
            base_config,
            auto_scale_enabled=auto_count > 0,
            spot_tracking_enabled=tracking_count > 0,
        )
        self._analysis_config_by_key[key] = aggregate
        return aggregate

    def _invalidate_analysis_cache_locked(self, key: str) -> None:
        self._analysis_revision_by_key[key] = self._analysis_revision_by_key.get(key, 0) + 1
        self._analyzed_frame_cache_by_key.pop(key, None)

    def update_analysis_settings(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        analysis: dict[str, Any] | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        key = self.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)
        with self._lock:
            current = self._analysis_config_by_key.get(key, CCDAnalysisConfig())
            updated = update_analysis_config(current, analysis)
            changed = updated != current

            if isinstance(analysis, dict):
                raw_client_id = client_id or analysis.get("client_id") or analysis.get("window_id")
                normalized_client_id = str(raw_client_id).strip() if raw_client_id not in (None, "") else "__legacy_single_client__"
                client_active = analysis.get("client_active", analysis.get("viewer_active", True))
                client_active = bool(client_active) if isinstance(client_active, bool) else str(client_active).strip().lower() not in {"0", "false", "no", "off", "disabled"}
                client_changed = self._set_analysis_client_state_locked(
                    key,
                    client_id=normalized_client_id,
                    auto_enabled=bool(updated.auto_scale_enabled),
                    tracking_enabled=bool(updated.spot_tracking_enabled),
                    client_active=client_active,
                )
                changed = changed or client_changed

            aggregate = self._refresh_aggregate_analysis_config_locked(key, updated)
            if changed:
                self._invalidate_analysis_cache_locked(key)
            state = self._analysis_state_snapshot_by_key_locked(key)
            metadata = aggregate.to_metadata()
            metadata.update(
                {
                    "auto_count": state["auto_count"],
                    "tracking_count": state["tracking_count"],
                    "analyze_count": state["analyze_count"],
                    "analyze_enabled": state["analyze_enabled"],
                    "analysis_revision": state["revision"],
                }
            )
            return metadata

    def unregister_analysis_client(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        if client_id in (None, ""):
            return self._analysis_state_snapshot(source=source, agent_host=agent_host, agent_port=agent_port)
        key = self.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)
        with self._lock:
            clients = self._analysis_clients_by_key.setdefault(key, {})
            if str(client_id) in clients:
                clients.pop(str(client_id), None)
                current = self._analysis_config_by_key.get(key, CCDAnalysisConfig())
                self._refresh_aggregate_analysis_config_locked(key, current)
                self._invalidate_analysis_cache_locked(key)
            return dict(self._analysis_state_snapshot_by_key_locked(key))


    def analysis_state(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
    ) -> dict[str, Any]:
        state = self._analysis_state_snapshot(source=source, agent_host=agent_host, agent_port=agent_port)
        config = state.pop("config")
        state["analysis_config"] = config.to_metadata()
        return state

    def debug_state(self) -> dict[str, Any]:
        """Return a non-mutating snapshot of CCD manager runtime state.

        This is intended for development/debugging.  It deliberately avoids
        creating missing camera instances and does not contact external CCD
        agents; it only reports objects already known to this VIGAS backend.
        """
        with self._lock:
            source_descriptors = [camera.descriptor() for camera in self._source_templates.values()]
            keys = sorted(
                set(self._cameras_by_key)
                | set(self._analysis_config_by_key)
                | set(self._analysis_clients_by_key)
                | set(self._analysis_revision_by_key)
                | set(self._analyzed_frame_cache_by_key)
            )
            entries: list[dict[str, Any]] = []
            camera_refs: list[tuple[str, CameraBackend | None]] = []
            for key in keys:
                state = dict(self._analysis_state_snapshot_by_key_locked(key))
                config = state.pop("config")
                clients = {
                    client_id: dict(client_state)
                    for client_id, client_state in self._analysis_clients_by_key.get(key, {}).items()
                }
                cached = self._analyzed_frame_cache_by_key.get(key)
                entry: dict[str, Any] = {
                    "key": key,
                    "has_camera_object": key in self._cameras_by_key,
                    "analysis_revision": state.get("revision", 0),
                    "analysis_enabled": state.get("analyze_enabled", False),
                    "analysis_count": state.get("analyze_count", 0),
                    "auto_count": state.get("auto_count", 0),
                    "tracking_count": state.get("tracking_count", 0),
                    "analysis_clients": clients,
                    "analysis_config": config.to_metadata(),
                    "has_analyzed_frame_cache": cached is not None,
                    "cached_frame_id": cached[0] if cached is not None else None,
                    "cached_analysis_revision": cached[1] if cached is not None else None,
                    "cached_frame_bytes_len": len(cached[3]) if cached is not None else None,
                }
                entries.append(entry)
                camera_refs.append((key, self._cameras_by_key.get(key)))

        status_by_key: dict[str, dict[str, Any]] = {}
        for key, camera in camera_refs:
            if camera is None:
                continue
            try:
                status = camera.status()
            except Exception as exc:  # pragma: no cover - debug endpoint only
                status_by_key[key] = {"status_error": str(exc)}
                continue
            status_by_key[key] = {
                "camera_source": status.get("camera_source") or status.get("backend"),
                "agent_host": status.get("agent_host"),
                "agent_port": status.get("agent_port"),
                "connected": status.get("connected"),
                "available": status.get("available"),
                "acquiring": status.get("acquiring"),
                "frame_id": status.get("frame_id"),
                "timestamp": status.get("timestamp"),
                "width": status.get("width"),
                "height": status.get("height"),
                "dtype": status.get("dtype"),
                "camera_model": status.get("camera_model"),
                "camera_type": status.get("camera_type"),
                "sensor_size": status.get("sensor_size"),
                "bit_depth": status.get("bit_depth"),
                "settings": status.get("settings"),
                "error": status.get("error"),
                "warning": status.get("warning"),
            }

        for entry in entries:
            entry.update(status_by_key.get(entry["key"], {}))

        return {
            "default_source": self._default_source,
            "available_sources": source_descriptors,
            "camera_instances": entries,
        }

    def _analysis_config_snapshot(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
    ) -> CCDAnalysisConfig:
        return self._analysis_state_snapshot(source=source, agent_host=agent_host, agent_port=agent_port)["config"]

    def _with_instance_metadata(
        self,
        payload: dict[str, Any],
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
    ) -> dict[str, Any]:
        payload = dict(payload)
        source_id = self.normalize_source(source or payload.get("camera_source") or payload.get("backend"))
        host, port = self.normalize_agent_address(
            source=source_id,
            agent_host=agent_host if agent_host not in (None, "") else payload.get("agent_host"),
            agent_port=agent_port if agent_port not in (None, "") else payload.get("agent_port"),
        )
        key = self.camera_key(source=source_id, agent_host=host, agent_port=port)
        with self._lock:
            state = dict(self._analysis_state_snapshot_by_key_locked(key))
            config = state.pop("config")
        payload["analysis_config"] = config.to_metadata()
        payload["analyze_enabled"] = state["analyze_enabled"]
        payload["analyze_count"] = state["analyze_count"]
        payload["auto_count"] = state["auto_count"]
        payload["tracking_count"] = state["tracking_count"]
        payload["analysis_revision"] = state["revision"]
        payload["selected_source"] = source_id
        payload["active_source"] = source_id  # compatibility alias
        payload["camera_source"] = source_id
        payload["agent_host"] = host
        payload["agent_port"] = port
        payload["camera_instance_key"] = key
        return payload

    def connect(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        exposure_ms: float | None = None,
        gain: float | None = None,
    ) -> dict[str, Any]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        payload = camera.connect(
            agent_host=agent_host,
            agent_port=agent_port,
            exposure_ms=exposure_ms,
            gain=gain,
        )
        return self._with_instance_metadata(payload, source=source, agent_host=agent_host, agent_port=agent_port)

    def disconnect(self, *, source: str | None = None, agent_host: str | None = None, agent_port: int | None = None) -> dict[str, Any]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        payload = camera.disconnect()
        return self._with_instance_metadata(payload, source=source, agent_host=agent_host, agent_port=agent_port)

    def status(self, *, source: str | None = None, agent_host: str | None = None, agent_port: int | None = None) -> dict[str, Any]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        payload = camera.status()
        with self._lock:
            payload["available_sources"] = [cam.descriptor() for cam in self._source_templates.values()]
        return self._with_instance_metadata(payload, source=source, agent_host=agent_host, agent_port=agent_port)

    def update_settings(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        exposure_ms: float | None = None,
        gain: float | None = None,
    ) -> dict[str, Any]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        payload = camera.update_settings(exposure_ms=exposure_ms, gain=gain)
        return self._with_instance_metadata(payload, source=source, agent_host=agent_host, agent_port=agent_port)

    def start(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        exposure_ms: float | None = None,
        gain: float | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        key = self.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)
        try:
            payload = camera.start(exposure_ms=exposure_ms, gain=gain, client_id=client_id)
        except TypeError:
            payload = camera.start(exposure_ms=exposure_ms, gain=gain)
        with self._lock:
            self._analyzed_frame_cache_by_key.pop(key, None)
        return self._with_instance_metadata(payload, source=source, agent_host=agent_host, agent_port=agent_port)

    def single_shot(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        exposure_ms: float | None = None,
        gain: float | None = None,
    ) -> dict[str, Any]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        key = self.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)
        payload = camera.single_shot(exposure_ms=exposure_ms, gain=gain)
        with self._lock:
            self._analyzed_frame_cache_by_key.pop(key, None)
        return self._with_instance_metadata(payload, source=source, agent_host=agent_host, agent_port=agent_port)

    def stop(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        key = self.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)
        try:
            payload = camera.stop(client_id=client_id)
        except TypeError:
            payload = camera.stop()
        with self._lock:
            self._analyzed_frame_cache_by_key.pop(key, None)
        return self._with_instance_metadata(payload, source=source, agent_host=agent_host, agent_port=agent_port)

    def release_client(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        key = self.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)
        if hasattr(camera, "release_client"):
            payload = camera.release_client(client_id=client_id)
        else:
            payload = camera.stop()
        with self._lock:
            self._analyzed_frame_cache_by_key.pop(key, None)
        return self._with_instance_metadata(payload, source=source, agent_host=agent_host, agent_port=agent_port)

    def stop_all(self) -> None:
        with self._lock:
            cameras = list(self._cameras_by_key.values())
        for camera in cameras:
            try:
                if camera.is_acquiring():
                    camera.stop()
            except Exception:
                pass

    def wait_for_frame(
        self,
        *,
        source: str | None = None,
        agent_host: str | None = None,
        agent_port: int | None = None,
        after_frame_id: int = -1,
        timeout: float = 1.0,
    ) -> tuple[dict[str, Any], bytes | None]:
        camera = self.get_camera(source=source, agent_host=agent_host, agent_port=agent_port)
        meta, frame_bytes = camera.wait_for_frame(after_frame_id=after_frame_id, timeout=timeout)
        meta = self._with_instance_metadata(meta, source=source, agent_host=agent_host, agent_port=agent_port)
        if frame_bytes is None:
            return meta, None

        key = meta.get("camera_instance_key") or self.camera_key(source=source, agent_host=agent_host, agent_port=agent_port)
        try:
            frame_id = int(meta.get("frame_id", -1))
        except (TypeError, ValueError):
            frame_id = -1

        with self._lock:
            analysis_lock = self._frame_analysis_locks_by_key.setdefault(key, threading.Lock())

        # Serialize frame analysis per camera instance.  This makes the first
        # WebSocket client that receives a frame produce the shared analyzed_meta,
        # while other clients reuse it instead of histogramming the same frame.
        with analysis_lock:
            with self._lock:
                state = dict(self._analysis_state_snapshot_by_key_locked(key))
                config: CCDAnalysisConfig = state["config"]
                revision = int(state["revision"])
                cached = self._analyzed_frame_cache_by_key.get(key)
                if cached is not None and cached[0] == frame_id and cached[1] == revision and cached[3] is frame_bytes:
                    return dict(cached[2]), cached[3]

            analyzed_meta = analyze_ccd_frame(frame_bytes, meta, config)
            analyzed_meta = self._with_instance_metadata(analyzed_meta, source=source, agent_host=agent_host, agent_port=agent_port)

            with self._lock:
                cached = self._analyzed_frame_cache_by_key.get(key)
                if cached is not None and cached[0] == frame_id and cached[1] == revision and cached[3] is frame_bytes:
                    return dict(cached[2]), cached[3]
                self._analyzed_frame_cache_by_key[key] = (frame_id, revision, dict(analyzed_meta), frame_bytes)
            return analyzed_meta, frame_bytes



camera_manager = CameraManager()
