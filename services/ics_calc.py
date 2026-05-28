from __future__ import annotations

import numpy as np

from .common import finite_float_list


EE_REST_EV = 0.510998910e6
HC_EV_NM = 1239.841984
DENOM_EPS = 1e-15


def calc_ics_eg_vs_theta(lb_nm: float, ee_Mev: float, theta_ub_mrad: float, ndots: int = 1000) -> dict:
    """Compute inverse-Compton scattered gamma energy versus theta.

    Input units:
      lb_nm: laser wavelength [nm]
      ee_Mev: electron energy [MeV]
      theta_ub_mrad: upper bound of scattering angle [mrad]
    Output units:
      theta [mrad], eg [MeV], eg_max [MeV]
    """
    ndots = max(2, min(int(ndots), 20000))

    if lb_nm <= 0.0 or ee_Mev <= 0.0 or theta_ub_mrad <= 0.0:
        return {"ok": False, "message": "LB, EE, and THETA_UB must be positive.", "theta": [], "eg": [], "eg_max": 0.0}

    ee_ev = float(ee_Mev) * 1e6
    if ee_ev <= EE_REST_EV:
        return {"ok": False, "message": "Electron energy must exceed the electron rest energy.", "theta": [], "eg": [], "eg_max": 0.0}

    theta_rad = np.linspace(0.0, float(theta_ub_mrad) * 1e-3, ndots, dtype=float)
    ep_ev = HC_EV_NM / float(lb_nm)

    gamma = ee_ev / EE_REST_EV
    beta2 = 1.0 - 1.0 / (gamma * gamma)
    beta = np.sqrt(beta2) if beta2 > 0.0 else 0.0

    ep_over_ee = ep_ev / ee_ev
    denom = 1.0 + ep_over_ee - (beta - ep_over_ee) * np.cos(theta_rad)
    good = (denom > 0.0) & (np.abs(denom) >= DENOM_EPS)

    eg_mev = np.full_like(theta_rad, np.nan, dtype=float)
    eg_mev[good] = ep_ev * (1.0 + beta) / denom[good] / 1e6

    denom0 = 1.0 + ep_over_ee - (beta - ep_over_ee)
    eg_max = 0.0 if (denom0 <= 0.0 or abs(denom0) < DENOM_EPS) else ep_ev * (1.0 + beta) / denom0 / 1e6

    return {
        "ok": True,
        "message": "OK",
        "theta": finite_float_list(theta_rad * 1e3),
        "eg": finite_float_list(eg_mev),
        "eg_max": float(eg_max),
    }
