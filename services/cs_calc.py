from __future__ import annotations

import numpy as np

from .common import finite_float_list


ME_MEV = 0.51099895


def _clamp_bounds(lb_deg: float, ub_deg: float) -> tuple[float, float]:
    if not np.isfinite(lb_deg) or not np.isfinite(ub_deg):
        return 0.0, 180.0
    lb = float(np.clip(lb_deg, 0.0, 180.0))
    ub = float(np.clip(ub_deg, 0.0, 180.0))
    if lb >= ub:
        return 0.0, 180.0
    return lb, ub


def _clamp_single(theta_deg: float) -> float:
    if not np.isfinite(theta_deg):
        return 0.0
    return float(np.clip(theta_deg, 0.0, 180.0))


def _eg_at_theta(ei_Mev: float, theta_deg: float) -> float:
    theta_rad = np.deg2rad(_clamp_single(theta_deg))
    denom = 1.0 + (ei_Mev / ME_MEV) * (1.0 - np.cos(theta_rad))
    return float(ei_Mev / denom)


def calc_cs_eg_vs_theta(
    ei_Mev: float,
    theta_lb_deg: float,
    theta_ub_deg: float,
    theta_input1_deg: float,
    theta_input2_deg: float,
    ndots: int = 1000,
) -> dict:
    """Compute Compton scattered photon energy versus theta plus two point values."""
    ndots = max(2, min(int(ndots), 20000))
    if not np.isfinite(ei_Mev) or ei_Mev <= 0.0:
        return {"ok": False, "message": "Ei must be positive.", "theta": [], "eg": [], "eg_output1": 0.0, "eg_output2": 0.0}

    lb, ub = _clamp_bounds(float(theta_lb_deg), float(theta_ub_deg))
    theta_deg = np.linspace(lb, ub, ndots, dtype=float)
    theta_rad = np.deg2rad(theta_deg)
    denom = 1.0 + (float(ei_Mev) / ME_MEV) * (1.0 - np.cos(theta_rad))
    eg = float(ei_Mev) / denom

    return {
        "ok": True,
        "message": "OK",
        "theta": finite_float_list(theta_deg),
        "eg": finite_float_list(eg),
        "eg_output1": _eg_at_theta(float(ei_Mev), float(theta_input1_deg)),
        "eg_output2": _eg_at_theta(float(ei_Mev), float(theta_input2_deg)),
    }
