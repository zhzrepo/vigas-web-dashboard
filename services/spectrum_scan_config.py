from __future__ import annotations

from typing import Any

import numpy as np

from .common import as_float, as_int
from .spectrum_fit import _parse_float_array
from .spectrum_regularization import build_regular_options_from_raw
from .spectrum_scan import _as_bool, _estimate_raw_main_peak, _range_candidates_around


def build_fit_scan_pairs(
    emin_candidates: list[float],
    emax_candidates: list[float],
    e_min_available: float,
    e_max_available: float,
    min_width: float,
) -> list[tuple[float, float]]:
    pairs: list[tuple[float, float]] = []
    seen_pairs: set[tuple[float, float]] = set()
    for fit_min in emin_candidates:
        for fit_max in emax_candidates:
            fit_min = float(fit_min)
            fit_max = float(fit_max)
            if not np.isfinite(fit_min) or not np.isfinite(fit_max):
                continue
            if fit_max <= fit_min + min_width:
                continue
            if fit_max < e_min_available or fit_min > e_max_available:
                continue
            fit_min = max(fit_min, e_min_available)
            fit_max = min(fit_max, e_max_available)
            key = (round(fit_min, 9), round(fit_max, 9))
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            pairs.append((fit_min, fit_max))
    return pairs


def prepare_fit_scan_context_arrays(E: np.ndarray, S: np.ndarray, raw: dict[str, Any]) -> dict[str, Any]:
    """Validate scan parameters and build a lightweight scan configuration."""
    E = np.asarray(E, dtype=float)
    S = np.asarray(S, dtype=float)
    e_finite = E[np.isfinite(E)]
    if e_finite.size == 0:
        raise RuntimeError("No finite x-axis values are available for fitting.")
    e_min_available = float(np.nanmin(e_finite))
    e_max_available = float(np.nanmax(e_finite))
    binw = float(np.nanmedian(np.diff(e_finite))) if e_finite.size > 1 else 1.0
    min_width = max(abs(binw) * 5.0, 1e-6)

    raw_fit_min = as_float(raw, "fit_e_min", e_min_available)
    raw_fit_max = as_float(raw, "fit_e_max", e_max_available)
    default_fit_range = (
        np.isfinite(raw_fit_min)
        and np.isfinite(raw_fit_max)
        and abs(float(raw_fit_min)) < 1e-15
        and abs(float(raw_fit_max)) < 1e-15
    )
    if default_fit_range:
        fit_min0 = e_min_available
        fit_max0 = e_max_available
    else:
        fit_min0 = float(raw_fit_min)
        fit_max0 = float(raw_fit_max)
        if fit_max0 <= fit_min0:
            fit_max0 = e_max_available

    mode = as_int(raw, "fit_mode", 0)
    fit_linear = _as_bool(raw.get("fit_linear", True), default=True)
    fit_wls = _as_bool(raw.get("fit_wls", False), default=False)
    theta_list = _parse_float_array(raw.get("theta_deg", "30.0")) or [30.0]
    ch_source = as_int(raw, "ch_source", as_int(raw, "channel", 0))
    target_rb = as_float(raw, "fit_scan_target_rb", 1.5)
    if not np.isfinite(target_rb) or target_rb <= 0:
        target_rb = 1.5
    scan_step = as_float(raw, "fit_scan_step", 25.0)
    if not np.isfinite(scan_step) or abs(scan_step) <= 0:
        scan_step = 25.0
    scan_step = abs(float(scan_step))
    scan_span = as_float(raw, "fit_scan_span", 100.0)
    if not np.isfinite(scan_span) or scan_span < 0:
        scan_span = 100.0
    scan_span = abs(float(scan_span))
    max_fits = as_int(raw, "fit_scan_max_fits", 10000)
    max_fits = int(max(max_fits, 1))
    max_results = as_int(raw, "fit_scan_max_results", 20)
    max_results = int(min(max(max_results, 1), 200))
    scan_threads = as_int(raw, "fit_scan_threads", 16)
    if scan_threads <= 0:
        scan_threads = 16
    scan_threads = int(min(max(scan_threads, 1), 64))

    emin_candidates = _range_candidates_around(fit_min0, scan_span, scan_step, e_min_available, e_max_available)
    emax_candidates = _range_candidates_around(fit_max0, scan_span, scan_step, e_min_available, e_max_available)
    pairs = build_fit_scan_pairs(emin_candidates, emax_candidates, e_min_available, e_max_available, min_width)
    if not pairs:
        raise RuntimeError("No valid scan ranges. Check Scan ± or Scan Step.")
    if len(pairs) > max_fits:
        pairs = pairs[:max_fits]

    scan_search_min = float(min(p[0] for p in pairs))
    scan_search_max = float(max(p[1] for p in pairs))
    raw_main_peak = _estimate_raw_main_peak(E, S, scan_search_min, scan_search_max)
    regular_mu_peak = as_float(raw, "fit_peak_center", 0.0)
    if not np.isfinite(regular_mu_peak) or regular_mu_peak <= 0.0:
        regular_mu_peak = float(raw_main_peak.get("raw_main_peak_center", float("nan")))
    if not np.isfinite(regular_mu_peak) or regular_mu_peak <= 0.0:
        regular_mu_peak = 0.5 * (float(fit_min0) + float(fit_max0))
    regular_options = build_regular_options_from_raw(
        raw,
        mode=mode,
        mu_peak=float(regular_mu_peak),
        theta_deg=float(theta_list[0]) if theta_list else 30.0,
    )
    raw_plot_min = as_float(raw, "fit_plot_e_min", 0.0)
    raw_plot_max = as_float(raw, "fit_plot_e_max", 0.0)
    scan_config = {
        "mode": int(mode),
        "fit_linear": bool(fit_linear),
        "fit_wls": bool(fit_wls),
        "fit_plot_e_min": float(raw_plot_min),
        "fit_plot_e_max": float(raw_plot_max),
        "theta_list": list(theta_list),
        "ch_source": int(ch_source),
        "target_rb": float(target_rb),
        "regular_options": regular_options,
        "max_s": float(np.nanmax(S)) if np.asarray(S).size else 1.0,
        **raw_main_peak,
        "main_peak_max_sigma": 3.0,
    }
    return {
        "E": E,
        "S": S,
        "pairs": pairs,
        "scan_config": scan_config,
        "raw_main_peak": raw_main_peak,
        "target_rb": float(target_rb),
        "max_results": int(max_results),
        "scan_threads": int(scan_threads),
        "actual_threads": int(min(scan_threads, len(pairs))),
        "mode": int(mode),
        "fit_linear": bool(fit_linear),
        "fit_wls": bool(fit_wls),
    }
