from __future__ import annotations

from flask import Blueprint, jsonify, request

from services.cs_calc import calc_cs_eg_vs_theta
from services.ics_calc import calc_ics_eg_vs_theta
from services.polar_service import calc_polarization_from_text
from services.common import as_float, as_int, json_safe

bp = Blueprint("calc", __name__)


@bp.post("/api/ics/calc")
def api_ics_calc():
    data = request.get_json(silent=True) or {}
    result = calc_ics_eg_vs_theta(
        lb_nm=as_float(data, "LB", 800.0),
        ee_Mev=as_float(data, "EE", 201.0),
        theta_ub_mrad=as_float(data, "THETA_UB", 1.0),
        ndots=as_int(data, "NDOTS", 1000),
    )
    return jsonify(json_safe(result))


@bp.post("/api/cs/calc")
def api_cs_calc():
    data = request.get_json(silent=True) or {}
    result = calc_cs_eg_vs_theta(
        ei_Mev=as_float(data, "Ei", 1.0),
        theta_lb_deg=as_float(data, "THETA_LB", 0.0),
        theta_ub_deg=as_float(data, "THETA_UB", 180.0),
        theta_input1_deg=as_float(data, "THETA_INPUT1", 2.0),
        theta_input2_deg=as_float(data, "THETA_INPUT2", 30.0),
        ndots=as_int(data, "NDOTS", 1000),
    )
    return jsonify(json_safe(result))


@bp.post("/api/polar/calc")
def api_polar_calc():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(calc_polarization_from_text(
        str(data.get("data_text", "")),
        detector_angles_deg=data.get("detector_angles_deg", ""),
    )))
