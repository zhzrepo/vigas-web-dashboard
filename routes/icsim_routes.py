from __future__ import annotations

from flask import Blueprint, jsonify, request

from app_runtime import get_icsim_service

bp = Blueprint("icsim", __name__, url_prefix="/api/icsim")


@bp.post("/run")
def api_icsim_run():
    data = request.get_json(silent=True) or {}
    return jsonify(get_icsim_service().start_simulation(data))


@bp.get("/status")
def api_icsim_status():
    return jsonify(get_icsim_service().status())


@bp.post("/plot")
def api_icsim_plot():
    data = request.get_json(silent=True) or {}
    return jsonify(get_icsim_service().make_plots(data))
