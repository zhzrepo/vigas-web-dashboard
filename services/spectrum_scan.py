from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from .common import clean_str, finite_float_list
from .spectrum_fit import _fit_peak, _incident_energy_rb

def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float, np.integer, np.floating)):
        try:
            if not np.isfinite(float(value)):
                return default
        except Exception:
            return default
        return bool(value)
    text = clean_str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "y"}:
        return True
    if text in {"0", "false", "no", "off", "n"}:
        return False
    return default


def _range_candidates_around(center: float, span: float, step: float, lower: float, upper: float) -> list[float]:
    if not np.isfinite(center):
        return []
    span = abs(float(span)) if np.isfinite(span) else 100.0
    step = abs(float(step)) if np.isfinite(step) and abs(float(step)) > 0 else 25.0
    start = max(float(lower), float(center) - span)
    stop = min(float(upper), float(center) + span)
    if stop < start:
        start, stop = stop, start
    n = int(np.floor((stop - start) / step + 1e-12)) + 1
    vals = start + step * np.arange(max(n, 1), dtype=float)
    if vals.size == 0 or abs(float(vals[-1]) - stop) > max(1e-9, step * 1e-6):
        vals = np.append(vals, stop)
    return [float(v) for v in vals if np.isfinite(v)]


def _primary_finite_value(values: Any, default: float = float("nan")) -> float:
    arr = np.asarray(values, dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return float(default)
    return float(arr[0])


def _conservative_finite_value(values: Any, default: float = float("nan")) -> float:
    arr = np.asarray(values, dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return float(default)
    return float(np.nanmax(arr))


def _safe_float(value: Any, default: float = float("nan")) -> float:
    try:
        out = float(value)
    except Exception:
        return float(default)
    return out if np.isfinite(out) else float(default)


def _gaussian_smooth_1d(y: np.ndarray, sigma_bins: float = 2.0) -> np.ndarray:
    """Small numpy-only Gaussian smoother used for raw peak anchoring."""
    arr = np.asarray(y, dtype=float)
    if arr.size < 3:
        return arr.copy()
    sigma_bins = float(sigma_bins)
    if not np.isfinite(sigma_bins) or sigma_bins <= 0:
        return arr.copy()
    radius = max(1, int(np.ceil(4.0 * sigma_bins)))
    grid = np.arange(-radius, radius + 1, dtype=float)
    kernel = np.exp(-0.5 * (grid / sigma_bins) ** 2)
    kernel /= max(float(np.sum(kernel)), 1e-300)
    padded = np.pad(arr, radius, mode="edge")
    return np.convolve(padded, kernel, mode="same")[radius:-radius]


def _estimate_raw_main_peak(E: Any, S: Any, search_min: float, search_max: float) -> dict[str, float]:
    """Estimate a fixed raw-spectrum main-peak anchor before fit scanning.

    The anchor is intentionally model-independent.  It is used only to judge
    whether a candidate fit follows the observed main peak, not to determine
    EMG parameters.
    """
    Ex = np.asarray(E, dtype=float).ravel()
    Sy = np.asarray(S, dtype=float).ravel()
    lo = float(search_min)
    hi = float(search_max)
    if hi < lo:
        lo, hi = hi, lo
    mask = np.isfinite(Ex) & np.isfinite(Sy) & (Ex >= lo) & (Ex <= hi)
    Ex = Ex[mask]
    Sy = Sy[mask]
    if Ex.size < 5:
        return {
            "raw_main_peak_center": float("nan"),
            "raw_main_peak_sigma": float("nan"),
            "raw_main_peak_body_low": float("nan"),
            "raw_main_peak_body_high": float("nan"),
        }

    order = np.argsort(Ex)
    Ex = Ex[order]
    Sy = np.clip(Sy[order], 0.0, None)
    binw = float(np.nanmedian(np.diff(Ex))) if Ex.size > 1 else 1.0
    smooth_sigma_bins = max(1.0, min(4.0, 2.0 / max(abs(binw), 1e-12))) if abs(binw) > 0 else 2.0
    smooth_sigma_bins = min(max(smooth_sigma_bins, 1.0), 3.0)
    Ys = _gaussian_smooth_1d(Sy, sigma_bins=smooth_sigma_bins)
    bg = float(np.nanpercentile(Ys, 10.0)) if Ys.size else 0.0
    Y = Ys - bg
    Y[~np.isfinite(Y)] = 0.0
    Y[Y < 0.0] = 0.0
    ymax = float(np.nanmax(Y)) if Y.size else 0.0
    if not np.isfinite(ymax) or ymax <= 0:
        idx = int(np.nanargmax(Sy)) if Sy.size else 0
        center = float(Ex[idx]) if Ex.size else float("nan")
        sigma = abs(binw) if np.isfinite(binw) and binw != 0 else 1.0
        return {
            "raw_main_peak_center": center,
            "raw_main_peak_sigma": float(max(sigma, 1e-6)),
            "raw_main_peak_body_low": float(center - 2.0 * max(sigma, 1e-6)),
            "raw_main_peak_body_high": float(center + 2.0 * max(sigma, 1e-6)),
        }

    # Candidate maxima after smoothing.  Choosing among local maxima reduces
    # sensitivity to a single noisy bin while keeping the anchor tied to the
    # observed raw peak, not an EMG parameter.
    local = np.zeros_like(Y, dtype=bool)
    if Y.size >= 3:
        local[1:-1] = (Y[1:-1] >= Y[:-2]) & (Y[1:-1] >= Y[2:]) & (Y[1:-1] >= 0.05 * ymax)
    if not np.any(local):
        idx = int(np.nanargmax(Y))
    else:
        candidates = np.flatnonzero(local)
        idx = int(candidates[np.argmax(Y[candidates])])

    half = 0.5 * float(Y[idx])
    left = idx
    while left > 0 and Y[left] > half:
        left -= 1
    right = idx
    while right < Y.size - 1 and Y[right] > half:
        right += 1
    if right <= left:
        left = max(0, idx - 3)
        right = min(Y.size - 1, idx + 3)

    # Use the half-height region for a stable center close to the raw peak top.
    local_slice = slice(left, right + 1)
    weights = Y[local_slice]
    if float(np.sum(weights)) > 0:
        center = float(np.sum(Ex[local_slice] * weights) / np.sum(weights))
        var = float(np.sum(weights * (Ex[local_slice] - center) ** 2) / np.sum(weights))
        sigma = float(np.sqrt(max(var, 0.0)))
    else:
        center = float(Ex[idx])
        sigma = float("nan")

    fwhm = abs(float(Ex[right] - Ex[left])) if right > left else float("nan")
    if not np.isfinite(sigma) or sigma <= 0:
        sigma = fwhm / 2.355 if np.isfinite(fwhm) and fwhm > 0 else abs(binw)
    sigma = float(max(sigma, abs(binw), 1e-6))
    return {
        "raw_main_peak_center": center,
        "raw_main_peak_sigma": sigma,
        "raw_main_peak_body_low": float(center - 2.0 * sigma),
        "raw_main_peak_body_high": float(center + 2.0 * sigma),
    }


def _fit_background_from_peak(E: np.ndarray, peak: dict[str, Any]) -> np.ndarray:
    bg0 = _safe_float(peak.get("bg0"), float("nan"))
    bg1 = _safe_float(peak.get("bg1"), 0.0)
    bg_x0 = _safe_float(peak.get("bg_x0"), float("nan"))
    if not np.isfinite(bg0) or not np.isfinite(bg_x0):
        return np.zeros_like(E, dtype=float)
    return bg0 + bg1 * (E - bg_x0)


def _scan_bool_penalty(value: Any) -> float:
    return 0.0 if bool(value) else 1.0


def _scan_numeric(value: Any, bad: float = 1e9) -> float:
    val = _safe_float(value, float("nan"))
    return val if np.isfinite(val) else bad


def _score_target_fit(row: dict[str, Any]) -> tuple[float, float, float, float, float, float, float, float, float]:
    """Rank target-met candidates by main-peak physics before residuals."""
    core_nrmse = _scan_numeric(row.get("core_nrmse"))
    chi2 = _scan_numeric(row.get("reduced_chi2_poisson"))
    nrmse = _scan_numeric(row.get("nrmse"))
    tau_sigma = _scan_numeric(row.get("tau_sigma"), bad=float("nan"))
    tail_penalty = 0.0
    if np.isfinite(tau_sigma):
        # Keep tau/sigma as a soft diagnostic after residual metrics.  Values
        # above 3 are allowed but gradually penalized; values above 5 normally
        # fail shape_ok already.
        tail_penalty = max(0.0, tau_sigma - 3.0)
    margin = _scan_numeric(row.get("margin_rms"), bad=float("nan"))
    width = _scan_numeric(row.get("width"), bad=0.0)
    return (
        _scan_bool_penalty(row.get("main_peak_ok")),
        _scan_bool_penalty(row.get("coverage_ok")),
        _scan_bool_penalty(row.get("shape_ok")),
        core_nrmse,
        chi2,
        nrmse,
        tail_penalty,
        -margin if np.isfinite(margin) else 1e9,
        -width,
    )


def _score_fit_scan_row(row: dict[str, Any], target_rb: float) -> tuple[float, ...]:
    """Full scan sorting key requested for EMG fit-range scans."""
    rb = _scan_numeric(row.get("e_incident_rb_primary"), bad=float("nan"))
    rb_miss = max(0.0, rb - float(target_rb)) if np.isfinite(rb) else 1e9
    return (
        _scan_bool_penalty(row.get("target_ok")),
        *_score_target_fit(row),
        rb_miss,
    )


def _format_scan_value(value: Any, digits: int = 6) -> str:
    val = _safe_float(value, float("nan"))
    if not np.isfinite(val):
        return "nan"
    return f"{val:.{digits}g}"


def _format_target_scan_row_line(row: dict[str, Any], index: int) -> str:
    """Mirror the front-end scan-result summary for CSV export."""
    status = "ACCEPT" if bool(row.get("accepted_ok")) else ("TARGET" if bool(row.get("target_ok")) else "--")
    used_min = _safe_float(row.get("fit_e_min"), float("nan"))
    used_max = _safe_float(row.get("fit_e_max"), float("nan"))
    cand_min = _safe_float(row.get("scan_candidate_e_min"), float("nan"))
    cand_max = _safe_float(row.get("scan_candidate_e_max"), float("nan"))
    parts = [
        f"{index}. used fit range=[{_format_scan_value(used_min, 6)}, {_format_scan_value(used_max, 6)}] keV",
        f"fit RB={_format_scan_value(row.get('fit_rb_primary'), 6)}%",
        f"ΔE/E={_format_scan_value(row.get('e_incident_rb_primary'), 6)}%",
        f"E={_format_scan_value(row.get('e_incident_primary'), 6)} keV",
        f"μ={_format_scan_value(row.get('fit_mean_primary'), 6)}",
        f"σ={_format_scan_value(row.get('fit_rms_primary'), 6)}",
        f"mode={_format_scan_value(row.get('fit_mode_position'), 6)}",
        f"τ/σ={_format_scan_value(row.get('tau_sigma'), 6)}",
        f"core nRMSE={_format_scan_value(row.get('core_nrmse'), 6)}",
        f"nRMSE={_format_scan_value(row.get('nrmse'), 6)}",
        f"mainPeak={'OK' if bool(row.get('main_peak_ok')) else 'BAD'}",
        f"cover={'OK' if bool(row.get('coverage_ok')) else 'BAD'}",
        f"shape={'OK' if bool(row.get('shape_ok')) else 'BAD'}",
        f"mainDist={_format_scan_value(row.get('main_peak_distance_sigma'), 6)}σ",
        f"cover%={_format_scan_value(100.0 * _safe_float(row.get('coverage_fraction'), float('nan')), 6)}",
        status,
    ]
    if np.isfinite(cand_min) and np.isfinite(cand_max) and (
        (not np.isfinite(used_min))
        or (not np.isfinite(used_max))
        or abs(cand_min - used_min) > 1e-9
        or abs(cand_max - used_max) > 1e-9
    ):
        parts.append(f"candidate=[{_format_scan_value(cand_min, 6)}, {_format_scan_value(cand_max, 6)}] keV")
    return " | ".join(parts)


def _scan_target_csv_status(row: dict[str, Any]) -> str:
    return "ACCEPT" if bool(row.get("accepted_ok")) else ("TARGET" if bool(row.get("target_ok")) else "--")


def _write_target_met_scan_csv(
    rows: list[dict[str, Any]],
    *,
    panel_name: str,
    target_rb: float,
    raw_main_peak: dict[str, Any],
) -> str:
    """Write every target-met scan row to vigas-web-dashboard/data/*.csv.

    The CSV intentionally stores both machine-readable columns and a `summary`
    column matching the message-box scan-result style.
    """
    project_root = Path(__file__).resolve().parents[1]
    data_dir = project_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    safe_panel = "".join(ch.lower() if ch.isalnum() else "_" for ch in str(panel_name)).strip("_") or "spectrum"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = data_dir / f"{safe_panel}_fit_scan_target_met_{timestamp}.csv"

    sorted_rows = list(rows)
    sorted_rows.sort(key=lambda row: _score_fit_scan_row(row, target_rb))

    fieldnames = [
        "rank",
        "status",
        "accepted",
        "target_ok",
        "mainPeak",
        "cover",
        "shape",
        "used_fit_e_min_keV",
        "used_fit_e_max_keV",
        "candidate_e_min_keV",
        "candidate_e_max_keV",
        "fit_RB_percent",
        "deltaE_over_E_percent",
        "E_keV",
        "mu_keV",
        "sigma_keV",
        "mode_keV",
        "tau_over_sigma",
        "core_nRMSE",
        "nRMSE",
        "reduced_chi2_poisson",
        "mainDist_sigma",
        "cover_percent",
        "raw_body_cover_percent",
        "margin_rms",
        "fit_width_keV",
        "raw_main_peak_center_keV",
        "raw_main_peak_sigma_keV",
        "raw_main_peak_body_low_keV",
        "raw_main_peak_body_high_keV",
        "summary",
    ]

    def num(row: dict[str, Any], key: str) -> float:
        return _safe_float(row.get(key), float("nan"))

    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rank, row in enumerate(sorted_rows, start=1):
            writer.writerow({
                "rank": rank,
                "status": _scan_target_csv_status(row),
                "accepted": bool(row.get("accepted_ok")),
                "target_ok": bool(row.get("target_ok")),
                "mainPeak": "OK" if bool(row.get("main_peak_ok")) else "BAD",
                "cover": "OK" if bool(row.get("coverage_ok")) else "BAD",
                "shape": "OK" if bool(row.get("shape_ok")) else "BAD",
                "used_fit_e_min_keV": num(row, "fit_e_min"),
                "used_fit_e_max_keV": num(row, "fit_e_max"),
                "candidate_e_min_keV": num(row, "scan_candidate_e_min"),
                "candidate_e_max_keV": num(row, "scan_candidate_e_max"),
                "fit_RB_percent": num(row, "fit_rb_primary"),
                "deltaE_over_E_percent": num(row, "e_incident_rb_primary"),
                "E_keV": num(row, "e_incident_primary"),
                "mu_keV": num(row, "fit_mean_primary"),
                "sigma_keV": num(row, "fit_rms_primary"),
                "mode_keV": num(row, "fit_mode_position"),
                "tau_over_sigma": num(row, "tau_sigma"),
                "core_nRMSE": num(row, "core_nrmse"),
                "nRMSE": num(row, "nrmse"),
                "reduced_chi2_poisson": num(row, "reduced_chi2_poisson"),
                "mainDist_sigma": num(row, "main_peak_distance_sigma"),
                "cover_percent": 100.0 * num(row, "coverage_fraction"),
                "raw_body_cover_percent": 100.0 * num(row, "raw_body_coverage_fraction"),
                "margin_rms": num(row, "margin_rms"),
                "fit_width_keV": num(row, "width"),
                "raw_main_peak_center_keV": _safe_float(raw_main_peak.get("raw_main_peak_center"), float("nan")),
                "raw_main_peak_sigma_keV": _safe_float(raw_main_peak.get("raw_main_peak_sigma"), float("nan")),
                "raw_main_peak_body_low_keV": _safe_float(raw_main_peak.get("raw_main_peak_body_low"), float("nan")),
                "raw_main_peak_body_high_keV": _safe_float(raw_main_peak.get("raw_main_peak_body_high"), float("nan")),
                "summary": _format_target_scan_row_line(row, rank),
            })
    try:
        return str(csv_path.relative_to(project_root))
    except Exception:
        return str(csv_path)


_FIT_SCAN_WORKER_E: np.ndarray | None = None
_FIT_SCAN_WORKER_S: np.ndarray | None = None
_FIT_SCAN_WORKER_CONFIG: dict[str, Any] | None = None


def _init_fit_scan_worker(E: Any, S: Any, config: dict[str, Any]) -> None:
    """Initialize one process-pool worker with immutable scan data.

    E/S are sent once per worker by the ProcessPoolExecutor initializer.  Each
    candidate task then passes only a small (fit_min, fit_max) pair, avoiding a
    full spectrum copy for every submitted scan range.
    """
    global _FIT_SCAN_WORKER_E, _FIT_SCAN_WORKER_S, _FIT_SCAN_WORKER_CONFIG
    _FIT_SCAN_WORKER_E = np.asarray(E, dtype=float)
    _FIT_SCAN_WORKER_S = np.asarray(S, dtype=float)
    _FIT_SCAN_WORKER_CONFIG = dict(config)


def _run_fit_scan_worker(pair: tuple[float, float]) -> dict[str, Any]:
    """Fit one candidate range and return a lightweight scan row.

    The returned row deliberately omits the full fit_curve.  The main process
    recomputes a curve only for the current/final best candidate that needs to
    be drawn in the UI.
    """
    if _FIT_SCAN_WORKER_E is None or _FIT_SCAN_WORKER_S is None or _FIT_SCAN_WORKER_CONFIG is None:
        raise RuntimeError("Fit scan worker was not initialized.")
    E = _FIT_SCAN_WORKER_E
    S = _FIT_SCAN_WORKER_S
    config = _FIT_SCAN_WORKER_CONFIG
    fit_min, fit_max = float(pair[0]), float(pair[1])
    mode = int(config.get("mode", 0))
    fit_linear = bool(config.get("fit_linear", True))
    fit_wls = bool(config.get("fit_wls", False))
    theta_list = list(config.get("theta_list") or [30.0])
    ch_source = config.get("ch_source", None)
    target_rb = float(config.get("target_rb", 1.5))

    peak_guesses = []
    res = _fit_peak(
        E,
        S,
        fit_min,
        fit_max,
        mode,
        peak_guesses=peak_guesses,
        linear=fit_linear,
        wls=fit_wls,
        regular_options=dict(config.get("regular_options") or {}),
    )
    E_inc, E_rb = _incident_energy_rb(res["mean"], res["rms"], theta_list, ch_source=ch_source)
    calc_rb_primary = _conservative_finite_value(E_rb)
    e_inc_primary = _primary_finite_value(E_inc)
    mean_primary = _primary_finite_value(res["mean"])
    rms_primary = _conservative_finite_value(res["rms"])
    fit_rb_primary = _conservative_finite_value(res["rb"])

    m_win = np.isfinite(E) & np.isfinite(S) & (E >= fit_min) & (E <= fit_max)
    y_win = np.asarray(res["y_fit"], dtype=float)[m_win]
    s_win = S[m_win]
    finite_resid = np.isfinite(y_win) & np.isfinite(s_win)
    if np.any(finite_resid):
        resid = s_win[finite_resid] - y_win[finite_resid]
        rmse = float(np.sqrt(np.mean(resid ** 2)))
        dyn = float(np.nanmax(s_win[finite_resid]) - np.nanmin(s_win[finite_resid]))
        if not np.isfinite(dyn) or dyn <= 0:
            dyn = max(float(np.nanmean(np.abs(s_win[finite_resid]))), 1.0)
        nrmse = float(rmse / max(dyn, 1e-12))
        chi2_den = np.clip(np.abs(y_win[finite_resid]), 1.0, None)
        dof = max(int(np.sum(finite_resid)) - 4, 1)
        red_chi2 = float(np.sum((resid ** 2) / chi2_den) / dof)
    else:
        rmse = float("nan")
        nrmse = float("nan")
        red_chi2 = float("nan")

    margin_rms = float("nan")
    if np.isfinite(mean_primary) and np.isfinite(rms_primary) and rms_primary > 0:
        margin_rms = float(min(mean_primary - fit_min, fit_max - mean_primary) / rms_primary)

    target_ok = bool(np.isfinite(calc_rb_primary) and calc_rb_primary <= target_rb)
    fit_min_used = float(res.get("fit_e_min_used", fit_min))
    fit_max_used = float(res.get("fit_e_max_used", fit_max))
    width_used = float(fit_max_used - fit_min_used)

    peaks = list(res.get("peaks") or [])
    primary_peak = dict(peaks[0]) if peaks else {}
    fit_mode_pos = float("nan")
    tau_sigma = float("nan")
    core_nrmse = float("nan")
    fit_mu = _safe_float(primary_peak.get("mu"), mean_primary)
    fit_sigma = _safe_float(primary_peak.get("sigma"), rms_primary)
    fit_tau = _safe_float(primary_peak.get("tau"), float("nan"))

    if np.isfinite(fit_sigma) and fit_sigma > 0 and np.isfinite(fit_tau):
        tau_sigma = float(abs(fit_tau) / fit_sigma)

    # Determine the fitted peak mode from the fitted peak component rather
    # than from mu.  For EMG with linear background, subtract the background
    # before finding the maximum.
    m_used = np.isfinite(E) & (E >= fit_min_used) & (E <= fit_max_used)
    E_used = E[m_used]
    y_used_total = np.asarray(res.get("y_fit", np.full_like(E, np.nan)), dtype=float)[m_used]
    if E_used.size and y_used_total.size == E_used.size:
        y_signal = y_used_total - _fit_background_from_peak(E_used, primary_peak)
        finite_signal = np.isfinite(E_used) & np.isfinite(y_signal)
        if np.any(finite_signal):
            E_sig = E_used[finite_signal]
            y_sig = y_signal[finite_signal]
            fit_mode_pos = float(E_sig[int(np.nanargmax(y_sig))])

    if not np.isfinite(fit_mode_pos):
        fit_mode_pos = float(fit_mu) if np.isfinite(fit_mu) else float(mean_primary)

    raw_center = _safe_float(config.get("raw_main_peak_center"), float("nan"))
    raw_sigma = _safe_float(config.get("raw_main_peak_sigma"), float("nan"))
    raw_body_low = _safe_float(config.get("raw_main_peak_body_low"), float("nan"))
    raw_body_high = _safe_float(config.get("raw_main_peak_body_high"), float("nan"))
    main_peak_max_sigma = _safe_float(config.get("main_peak_max_sigma"), 3.0)
    main_peak_distance_sigma = float("nan")
    main_peak_ok = True
    if np.isfinite(raw_center) and np.isfinite(raw_sigma) and raw_sigma > 0 and np.isfinite(fit_mode_pos):
        main_peak_distance_sigma = float(abs(fit_mode_pos - raw_center) / raw_sigma)
        main_peak_ok = bool(main_peak_distance_sigma <= main_peak_max_sigma)

    # Core region used for fit-window coverage and core nRMSE.  For low-energy
    # EMG tails, the low side is allowed to extend with tau but capped so an
    # extremely large tau cannot force an unreasonably huge required window.
    sigma_for_region = fit_sigma if np.isfinite(fit_sigma) and fit_sigma > 0 else rms_primary
    tau_for_region = fit_tau if np.isfinite(fit_tau) and fit_tau > 0 else 0.0
    if not np.isfinite(sigma_for_region) or sigma_for_region <= 0:
        sigma_for_region = max(abs(fit_max_used - fit_min_used) / 8.0, 1e-6)
    low_tail_extent = max(2.0 * sigma_for_region, min(tau_for_region, 3.0 * sigma_for_region))
    core_low = float(fit_mode_pos - low_tail_extent) if np.isfinite(fit_mode_pos) else float(fit_mu - 2.0 * sigma_for_region)
    high_center = fit_mu if np.isfinite(fit_mu) else fit_mode_pos
    core_high = float(high_center + 2.0 * sigma_for_region) if np.isfinite(high_center) else float(fit_mode_pos + 2.0 * sigma_for_region)
    if np.isfinite(raw_body_low):
        core_low = float(min(core_low, raw_body_low))
    if np.isfinite(raw_body_high):
        core_high = float(max(core_high, raw_body_high))
    if not np.isfinite(core_low) or not np.isfinite(core_high) or core_high <= core_low:
        core_low = fit_min_used
        core_high = fit_max_used
    required_width = max(core_high - core_low, 1e-12)
    inter_low = max(fit_min_used, core_low)
    inter_high = min(fit_max_used, core_high)
    coverage_fraction = float(max(0.0, inter_high - inter_low) / required_width)

    raw_body_coverage_fraction = float("nan")
    if np.isfinite(raw_body_low) and np.isfinite(raw_body_high) and raw_body_high > raw_body_low:
        rb_lo = max(fit_min_used, raw_body_low)
        rb_hi = min(fit_max_used, raw_body_high)
        raw_body_coverage_fraction = float(max(0.0, rb_hi - rb_lo) / max(raw_body_high - raw_body_low, 1e-12))

    high_edge_required = float((fit_mu if np.isfinite(fit_mu) else fit_mode_pos) + 2.0 * sigma_for_region)
    high_edge_ok = bool(np.isfinite(high_edge_required) and fit_max_used >= high_edge_required - 0.25 * sigma_for_region)
    low_edge_ok = bool(fit_min_used <= core_low + 0.25 * sigma_for_region)
    raw_body_ok = bool((not np.isfinite(raw_body_coverage_fraction)) or raw_body_coverage_fraction >= 0.80)
    min_width_ok = bool(width_used >= max(4.0 * sigma_for_region, 1e-6))
    coverage_ok = bool(coverage_fraction >= 0.95 and raw_body_ok and high_edge_ok and low_edge_ok and min_width_ok)

    # Shape check for the desired left-tailed EMG: the mode should not be
    # noticeably to the high-energy side of mu, and tau/sigma should not be
    # wildly large.  Non-EMG modes pass this check by default.
    shape_ok = True
    if mode == 3:
        mode_mu_shift_sigma = float("nan")
        if np.isfinite(fit_mu) and np.isfinite(fit_mode_pos) and sigma_for_region > 0:
            mode_mu_shift_sigma = float((fit_mu - fit_mode_pos) / sigma_for_region)
        mode_side_ok = bool((not np.isfinite(mode_mu_shift_sigma)) or mode_mu_shift_sigma >= -0.25)
        tau_ok = bool(np.isfinite(tau_sigma) and tau_sigma <= 5.0)
        shape_ok = bool(mode_side_ok and tau_ok)
    else:
        mode_mu_shift_sigma = float("nan")

    if np.any(finite_resid) and np.isfinite(core_low) and np.isfinite(core_high):
        m_core = finite_resid & (E_used >= core_low) & (E_used <= core_high) if E_used.size == y_win.size else np.zeros_like(finite_resid, dtype=bool)
        # If the above shape does not match due to a guard edge case, compute
        # against the full fit-window arrays explicitly.
        if m_core.size != s_win[finite_resid].size:
            m_core = np.zeros(0, dtype=bool)
        # Easier and safer: recompute on full arrays inside the used window.
        E_win_used = E[m_win]
        y_win_total = np.asarray(res["y_fit"], dtype=float)[m_win]
        core_mask = np.isfinite(E_win_used) & np.isfinite(y_win_total) & np.isfinite(s_win) & (E_win_used >= core_low) & (E_win_used <= core_high)
        if np.any(core_mask):
            core_resid = s_win[core_mask] - y_win_total[core_mask]
            core_rmse = float(np.sqrt(np.mean(core_resid ** 2)))
            core_dyn = float(np.nanmax(s_win[core_mask]) - np.nanmin(s_win[core_mask]))
            if not np.isfinite(core_dyn) or core_dyn <= 0:
                core_dyn = max(float(np.nanmean(np.abs(s_win[core_mask]))), 1.0)
            core_nrmse = float(core_rmse / max(core_dyn, 1e-12))
    if not np.isfinite(core_nrmse):
        core_nrmse = nrmse

    accepted_ok = bool(target_ok and main_peak_ok and coverage_ok and shape_ok)
    return {
        "fit_e_min": fit_min_used,
        "fit_e_max": fit_max_used,
        "fit_n_points": int(res.get("fit_n_points", 0)),
        "scan_candidate_e_min": float(fit_min),
        "scan_candidate_e_max": float(fit_max),
        "width": float(width_used),
        "target_ok": target_ok,
        "accepted_ok": accepted_ok,
        "main_peak_ok": bool(main_peak_ok),
        "coverage_ok": bool(coverage_ok),
        "shape_ok": bool(shape_ok),
        "fit_mode_position": float(fit_mode_pos),
        "tau_sigma": float(tau_sigma),
        "core_nrmse": float(core_nrmse),
        "main_peak_distance_sigma": float(main_peak_distance_sigma),
        "coverage_fraction": float(coverage_fraction),
        "raw_body_coverage_fraction": float(raw_body_coverage_fraction),
        "core_region_low": float(core_low),
        "core_region_high": float(core_high),
        "mode_mu_shift_sigma": float(mode_mu_shift_sigma),
        "target_rb": float(target_rb),
        "e_incident": finite_float_list(E_inc),
        "e_incident_rb": finite_float_list(E_rb),
        "e_incident_primary": float(e_inc_primary),
        "e_incident_rb_primary": float(calc_rb_primary),
        "fit_mean": finite_float_list(res["mean"]),
        "fit_rms": finite_float_list(res["rms"]),
        "fit_rb": finite_float_list(res["rb"]),
        "fit_mean_primary": float(mean_primary),
        "fit_rms_primary": float(rms_primary),
        "fit_rb_primary": float(fit_rb_primary),
        "rmse": float(rmse),
        "nrmse": float(nrmse),
        "reduced_chi2_poisson": float(red_chi2),
        "margin_rms": float(margin_rms),
        "peaks": peaks,
        "regularization": res.get("regularization", {"enabled": False}),
    }


