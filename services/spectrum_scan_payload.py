from __future__ import annotations

from typing import Any

import numpy as np

from .common import finite_float_list
from .spectrum_fit import _fit_peak


def make_fit_scan_curve_payload(
    row: dict[str, Any] | None,
    *,
    E: np.ndarray,
    S: np.ndarray,
    e_axis_payload: list[float],
    scan_config: dict[str, Any],
    target_rb: float,
    mode: int,
    fit_linear: bool,
    fit_wls: bool,
    state: str,
    message: str,
) -> dict[str, Any] | None:
    """Recompute only the fit curve needed for UI drawing."""
    if row is None:
        return None
    fit_min_candidate = float(row.get("scan_candidate_e_min", row.get("fit_e_min", float("nan"))))
    fit_max_candidate = float(row.get("scan_candidate_e_max", row.get("fit_e_max", float("nan"))))
    fit_curve: list[float] = []
    peaks = row.get("peaks", [])
    fit_bg_x0 = float("nan")
    res_curve: dict[str, Any] | None = None
    try:
        raw_plot_min = float(scan_config.get("fit_plot_e_min", 0.0) or 0.0)
        raw_plot_max = float(scan_config.get("fit_plot_e_max", 0.0) or 0.0)
        default_curve_range = (abs(raw_plot_min) < 1e-15 and abs(raw_plot_max) < 1e-15) or raw_plot_max <= raw_plot_min
        curve_min = fit_min_candidate if default_curve_range else raw_plot_min
        curve_max = fit_max_candidate if default_curve_range else raw_plot_max
        res_curve = _fit_peak(
            E,
            S,
            fit_min_candidate,
            fit_max_candidate,
            mode,
            peak_guesses=[],
            linear=fit_linear,
            wls=fit_wls,
            regular_options=dict(scan_config.get("regular_options") or {}),
            curve_e_min=curve_min,
            curve_e_max=curve_max,
        )
        fit_curve = finite_float_list(res_curve["y_fit"])
        peaks = res_curve.get("peaks", peaks)
        fit_bg_x0 = float(res_curve.get("bg_x0", float("nan")))
    except Exception:
        # Keep progress/result metadata usable even if a best-curve redraw
        # fails unexpectedly.  The scan row itself has already succeeded.
        fit_curve = []
    return {
        "ok": True,
        "state": state,
        "message": message,
        "target_ok": bool(row.get("target_ok", False)),
        "target_rb": float(target_rb),
        "e_axis": e_axis_payload,
        "fit_curve": fit_curve,
        "peaks": peaks,
        "fit_bg_x0": fit_bg_x0,
        "regularization": row.get("regularization", {"enabled": False}),
        "fit_linear": bool(fit_linear),
        "fit_wls": bool(fit_wls),
        "fit_mode": int(mode),
        "fit_e_min": float(row["fit_e_min"]),
        "fit_e_max": float(row["fit_e_max"]),
        "fit_curve_e_min": float(res_curve.get("fit_curve_e_min_used", float("nan"))) if res_curve else float("nan"),
        "fit_curve_e_max": float(res_curve.get("fit_curve_e_max_used", float("nan"))) if res_curve else float("nan"),
        "fit_n_points": int(row.get("fit_n_points", 0)),
        "fit_range_was_default": False,
        "fit_mean": row["fit_mean"],
        "fit_rms": row["fit_rms"],
        "fit_rb": row["fit_rb"],
        "fit_mean_primary": float(row.get("fit_mean_primary", float("nan"))),
        "fit_rms_primary": float(row.get("fit_rms_primary", float("nan"))),
        "fit_rb_primary": float(row.get("fit_rb_primary", float("nan"))),
        "e_incident_primary": float(row.get("e_incident_primary", float("nan"))),
        "e_incident_rb_primary": float(row.get("e_incident_rb_primary", float("nan"))),
        "nrmse": float(row.get("nrmse", float("nan"))),
        "core_nrmse": float(row.get("core_nrmse", float("nan"))),
        "reduced_chi2_poisson": float(row.get("reduced_chi2_poisson", float("nan"))),
        "accepted_ok": bool(row.get("accepted_ok", False)),
        "main_peak_ok": bool(row.get("main_peak_ok", False)),
        "coverage_ok": bool(row.get("coverage_ok", False)),
        "shape_ok": bool(row.get("shape_ok", False)),
        "fit_mode_position": float(row.get("fit_mode_position", float("nan"))),
        "tau_sigma": float(row.get("tau_sigma", float("nan"))),
        "main_peak_distance_sigma": float(row.get("main_peak_distance_sigma", float("nan"))),
        "coverage_fraction": float(row.get("coverage_fraction", float("nan"))),
        "scan_candidate_e_min": fit_min_candidate,
        "scan_candidate_e_max": fit_max_candidate,
    }
