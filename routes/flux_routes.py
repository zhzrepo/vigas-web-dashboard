from __future__ import annotations

from flask import Blueprint, jsonify, request

from app_runtime import get_flux_service
from services.common import json_safe

bp = Blueprint("flux", __name__, url_prefix="/api/flux")


@bp.get("/status")
def api_flux_status():
    return jsonify(json_safe(get_flux_service().status()))


@bp.post("/load_hist")
def api_flux_load_hist():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_flux_service().load_hist(data)))


@bp.post("/load_time_series")
def api_flux_load_time_series():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_flux_service().load_time_series(data)))


@bp.post("/load")
def api_flux_load():
    """Backward-compatible alias for the histogram endpoint."""
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_flux_service().load_hist(data)))


@bp.post("/fit")
def api_flux_fit():
    data = request.get_json(silent=True) or {}
    return jsonify(json_safe(get_flux_service().fit(data)))
