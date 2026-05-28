from __future__ import annotations

from flask import Blueprint, jsonify, request

from services.camera_base import CameraError
from services.camera_manager import camera_manager
from services.ccd_api_helpers import (
    apply_analysis_settings,
    ccd_debug_state_payload,
    read_agent_config,
    read_camera_settings,
    read_client_id,
    with_ws_info,
)
from services.ccd_viewer_state import schedule_idle_stop_if_needed, viewer_snapshot

bp = Blueprint("ccd", __name__)


def _json_error(message: str, status_code: int = 400):
    return jsonify({"ok": False, "error": message}), status_code


@bp.get("/api/ccd/sources")
def ccd_sources():
    return jsonify(camera_manager.sources())


@bp.get("/api/ccd/status")
def ccd_status():
    source = request.args.get("camera_source") or None
    try:
        agent_host, agent_port = read_agent_config(request.args)
        status = camera_manager.status(source=source, agent_host=agent_host, agent_port=agent_port)
        active_viewers, revision, _ = viewer_snapshot(source, agent_host, agent_port)
        if active_viewers == 0 and status.get("local_acquiring", status.get("acquiring")):
            schedule_idle_stop_if_needed(source, agent_host, agent_port, revision)
        return jsonify(with_ws_info(status, source=source, agent_host=agent_host, agent_port=agent_port))
    except ValueError as exc:
        return _json_error(str(exc), 400)
    except CameraError as exc:
        return _json_error(str(exc), exc.status_code)


@bp.get("/api/ccd/debug/state")
def ccd_debug_state():
    return jsonify(ccd_debug_state_payload())


@bp.post("/api/ccd/settings")
def ccd_settings():
    payload = request.get_json(silent=True) or {}
    source = payload.get("camera_source", "fake")
    try:
        apply_analysis_settings(payload)
        exposure_ms, gain = read_camera_settings(payload)
        agent_host, agent_port = read_agent_config(payload)
        status = camera_manager.update_settings(
            source=source,
            agent_host=agent_host,
            agent_port=agent_port,
            exposure_ms=exposure_ms,
            gain=gain,
        )
    except ValueError as exc:
        return _json_error(str(exc), 400)
    except CameraError as exc:
        return _json_error(str(exc), exc.status_code)
    return jsonify(with_ws_info(status, source=source, agent_host=agent_host, agent_port=agent_port))


@bp.post("/api/ccd/analysis-settings")
def ccd_analysis_settings():
    payload = request.get_json(silent=True) or {}
    source = payload.get("camera_source")
    try:
        apply_analysis_settings(payload)
        agent_host, agent_port = read_agent_config(payload)
        status = camera_manager.status(source=source, agent_host=agent_host, agent_port=agent_port)
    except ValueError as exc:
        return _json_error(str(exc), 400)
    except CameraError as exc:
        return _json_error(str(exc), exc.status_code)
    return jsonify(with_ws_info(status, source=source, agent_host=agent_host, agent_port=agent_port))


@bp.post("/api/ccd/connect")
def ccd_connect():
    payload = request.get_json(silent=True) or {}
    source = payload.get("camera_source", "fake")
    try:
        apply_analysis_settings(payload)
        exposure_ms, gain = read_camera_settings(payload)
        agent_host, agent_port = read_agent_config(payload)
        status = camera_manager.connect(
            source=source,
            agent_host=agent_host,
            agent_port=agent_port,
            exposure_ms=exposure_ms,
            gain=gain,
        )
    except ValueError as exc:
        return _json_error(str(exc), 400)
    except CameraError as exc:
        return _json_error(str(exc), exc.status_code)
    return jsonify(with_ws_info(status, source=source, agent_host=agent_host, agent_port=agent_port))


@bp.post("/api/ccd/disconnect")
def ccd_disconnect():
    payload = request.get_json(silent=True) or {}
    source = payload.get("camera_source")
    try:
        agent_host, agent_port = read_agent_config(payload)
        return jsonify(with_ws_info(
            camera_manager.disconnect(source=source, agent_host=agent_host, agent_port=agent_port),
            source=source,
            agent_host=agent_host,
            agent_port=agent_port,
        ))
    except ValueError as exc:
        return _json_error(str(exc), 400)
    except CameraError as exc:
        return _json_error(str(exc), exc.status_code)


@bp.post("/api/ccd/start")
def ccd_start():
    payload = request.get_json(silent=True) or {}
    source = payload.get("camera_source", "fake")
    try:
        apply_analysis_settings(payload)
        exposure_ms, gain = read_camera_settings(payload)
        agent_host, agent_port = read_agent_config(payload)
        client_id = read_client_id(payload)
        current = camera_manager.status(source=source, agent_host=agent_host, agent_port=agent_port)
        if not current.get("connected"):
            raise CameraError(
                "Camera is not connected. Please click Connect first and wait until the camera state is CONNECTED before starting live acquisition.",
                status_code=409,
            )
        # Always call start, even if the Agent is already acquiring, so this
        # browser/machine is registered as a separate live client.  The Agent
        # keeps the hardware running until all registered clients stop.
        status = camera_manager.start(
            source=source,
            agent_host=agent_host,
            agent_port=agent_port,
            exposure_ms=exposure_ms,
            gain=gain,
            client_id=client_id,
        )
        active_viewers, revision, _ = viewer_snapshot(source, agent_host, agent_port)
        if active_viewers == 0 and status.get("local_acquiring", status.get("acquiring")):
            schedule_idle_stop_if_needed(source, agent_host, agent_port, revision)
    except ValueError as exc:
        return _json_error(str(exc), 400)
    except CameraError as exc:
        return _json_error(str(exc), exc.status_code)
    return jsonify(with_ws_info(status, source=source, agent_host=agent_host, agent_port=agent_port))


@bp.post("/api/ccd/single-shot")
def ccd_single_shot():
    payload = request.get_json(silent=True) or {}
    source = payload.get("camera_source", "fake")
    try:
        apply_analysis_settings(payload)
        exposure_ms, gain = read_camera_settings(payload)
        agent_host, agent_port = read_agent_config(payload)
        current = camera_manager.status(source=source, agent_host=agent_host, agent_port=agent_port)
        if not current.get("connected"):
            raise CameraError(
                "Camera is not connected. Please click Connect first and wait until the camera state is CONNECTED before taking a single shot.",
                status_code=409,
            )
        if current.get("acquiring"):
            raise CameraError("Camera is already acquiring. Click Stop before taking a single shot.", status_code=409)
        status = camera_manager.single_shot(
            source=source,
            agent_host=agent_host,
            agent_port=agent_port,
            exposure_ms=exposure_ms,
            gain=gain,
        )
    except ValueError as exc:
        return _json_error(str(exc), 400)
    except CameraError as exc:
        return _json_error(str(exc), exc.status_code)
    return jsonify(with_ws_info(status, source=source, agent_host=agent_host, agent_port=agent_port))


@bp.post("/api/ccd/stop")
def ccd_stop():
    payload = request.get_json(silent=True) or {}
    source = payload.get("camera_source")
    try:
        agent_host, agent_port = read_agent_config(payload)
        client_id = read_client_id(payload)
        # Stop releases only this browser/client from the selected Agent stream.
        # The CCD Agent owns the cross-machine live-client count and stops the
        # physical EMCCD only when no clients remain.
        status = camera_manager.stop(source=source, agent_host=agent_host, agent_port=agent_port, client_id=client_id)
        return jsonify(with_ws_info(
            status,
            source=source,
            agent_host=agent_host,
            agent_port=agent_port,
        ))
    except ValueError as exc:
        return _json_error(str(exc), 400)
    except CameraError as exc:
        return _json_error(str(exc), exc.status_code)
