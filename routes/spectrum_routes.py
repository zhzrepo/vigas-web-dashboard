from __future__ import annotations

from flask import Blueprint, jsonify, request

from app_runtime import get_spectrum_service
from services.spectrum_service import SpectrumService
from services.common import as_int, json_safe

bp = Blueprint("spectrum", __name__, url_prefix="/api/spectrum")


@bp.get("/status")
def api_spectrum_status():
    return jsonify(json_safe(get_spectrum_service().status()))


@bp.get("/calibration")
def api_spectrum_calibration():
    ch_source = as_int(request.args, "ch", 0)

    calib = SpectrumService.calibration_for_channel(ch_source)
    if calib is None:
        return jsonify(json_safe({"ok": False, "message": f"Channel {ch_source} is out of range."}))

    c0, c1 = calib
    return jsonify(json_safe({
        "ok": True,
        "ch_source": ch_source,
        "cal_c0": c0,
        "cal_c1": c1,
    }))


@bp.post("/load")
def api_spectrum_load():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_spectrum_service().load_and_hist(data)))


@bp.post("/fit")
def api_spectrum_fit():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_spectrum_service().fit(data)))




@bp.post("/fit-scan/start")
def api_spectrum_fit_scan_start():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_spectrum_service().fit_range_scan_start(data)))


@bp.get("/fit-scan/status")
def api_spectrum_fit_scan_status():
    return jsonify(json_safe(get_spectrum_service().fit_range_scan_status()))


@bp.post("/fit-scan/cancel")
def api_spectrum_fit_scan_cancel():
    return jsonify(json_safe(get_spectrum_service().fit_range_scan_cancel()))

@bp.post("/fit-scan")
def api_spectrum_fit_scan():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_spectrum_service().fit_range_scan(data)))


@bp.post("/calculate")
def api_spectrum_calculate():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_spectrum_service().calculate_incident(data)))
