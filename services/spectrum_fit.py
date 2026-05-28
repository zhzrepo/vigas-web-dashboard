from __future__ import annotations

from typing import Any

import warnings

import numpy as np

try:
    from scipy.optimize import OptimizeWarning, curve_fit  # type: ignore
    from scipy.special import erfc, erfcx  # type: ignore
except Exception:  # pragma: no cover - optional runtime dependency
    curve_fit = None
    OptimizeWarning = Warning
    erfc = None
    erfcx = None

from .common import clean_str

ME_C2_KEV = 510.9989461


def _curve_fit_quiet(*args, **kwargs):
    """Run scipy curve_fit without printing covariance-estimation warnings.

    During fit-range scans, some candidate windows converge to usable best-fit
    parameters but scipy cannot estimate the parameter covariance matrix.  This
    project does not use the covariance output, so keep the optimized parameters
    and suppress the noisy OptimizeWarning instead of flooding the server log.
    """
    if curve_fit is None:
        raise RuntimeError("scipy is not installed. Install requirements.txt first.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", OptimizeWarning)
        return curve_fit(*args, **kwargs)


def _parse_float_list(v: Any) -> list[float]:
    s = clean_str(v)
    if not s:
        return []
    out = []
    for p in s.split(","):
        p = p.strip()
        if not p:
            continue
        try:
            out.append(float(p))
        except Exception:
            pass
    return out


def _parse_float_array(v: Any) -> list[float]:
    if isinstance(v, (list, tuple, np.ndarray)):
        out: list[float] = []
        for item in v:
            if item is None:
                out.append(float("nan"))
                continue
            try:
                out.append(float(item))
            except Exception:
                out.append(float("nan"))
        return out
    return _parse_float_list(v)


def _moving_average_smooth(y: np.ndarray, width: int = 5) -> np.ndarray:
    y = np.asarray(y, dtype=float)
    width = int(max(width, 1))
    if width <= 1 or y.size < 3:
        return y.copy()
    if width % 2 == 0:
        width += 1
    width = min(width, max(1, y.size // 2 * 2 - 1))
    if width <= 1:
        return y.copy()
    kernel = np.ones(width, dtype=float) / float(width)
    return np.convolve(y, kernel, mode="same")


def _crossing_index_left(y: np.ndarray, start: int, threshold: float) -> int:
    idx = int(start)
    while idx > 0 and y[idx] > threshold:
        idx -= 1
    return idx


def _crossing_index_right(y: np.ndarray, start: int, threshold: float) -> int:
    idx = int(start)
    n = int(y.size)
    while idx < n - 1 and y[idx] > threshold:
        idx += 1
    return idx


def _auto_emg_roi(
    E_full: np.ndarray,
    S_full: np.ndarray,
    *,
    peak_center: float = 0.0,
    left_level: float = 0.50,
    right_level: float = 0.10,
    left_expand: float = 2.5,
    right_expand: float = 1.2,
    min_width: float = 100.0,
    max_width: float = 800.0,
) -> dict[str, Any]:
    """Return a single deterministic fit ROI from the spectrum shape.

    This is not a scan.  The UI default fit range 0/0 uses this rule so the
    fitted ROI is reproducible and explicit in the response.
    """
    E = np.asarray(E_full, dtype=float)
    S = np.asarray(S_full, dtype=float)
    m = np.isfinite(E) & np.isfinite(S)
    if not np.any(m):
        raise RuntimeError("No finite spectrum points are available for auto ROI.")
    E = E[m]
    S = S[m]
    order = np.argsort(E, kind="mergesort")
    E = E[order]
    S = S[order]
    y = _moving_average_smooth(np.clip(S, 0.0, None), width=5)
    if y.size == 0 or float(np.nanmax(y)) <= 0.0:
        raise RuntimeError("No positive counts are available for auto ROI.")

    center_value = float(peak_center) if np.isfinite(float(peak_center or 0.0)) else 0.0
    peak_mode_used = "auto"

    if center_value > 0.0:
        # Manual mode: the user-provided μ is used directly as the reference
        # peak position.  The nearest data bin is used only as the starting
        # index for threshold crossing and local background estimation.
        peak_mode_used = "manual"
        peak_idx = int(np.argmin(np.abs(E - center_value)))
        peak_center_used = float(center_value)
    else:
        peak_idx = int(np.argmax(y))
        peak_center_used = float(E[peak_idx])

    # Background from a broad local window around the peak.  Fall back to the
    # full spectrum when the local mask is too small.
    bg_half_width = max(float(max_width), 10.0)
    local_bg = (E >= E[peak_idx] - bg_half_width) & (E <= E[peak_idx] + bg_half_width)
    if int(np.count_nonzero(local_bg)) < 5:
        local_bg = np.ones_like(E, dtype=bool)
    bkg = float(np.percentile(y[local_bg], 10.0))
    height = float(y[peak_idx] - bkg)
    if height <= 0.0:
        width = min(max_width, max(min_width, 100.0))
        roi_min = float(peak_center_used - 0.4 * width)
        roi_max = float(peak_center_used + 0.6 * width)
    else:
        left_threshold = bkg + float(left_level) * height
        right_threshold = bkg + float(right_level) * height
        left_idx = _crossing_index_left(y, peak_idx, left_threshold)
        right_idx = _crossing_index_right(y, peak_idx, right_threshold)
        peak_ref = float(peak_center_used)
        wl = max(float(peak_ref - E[left_idx]), float(np.nanmedian(np.diff(E))) if E.size > 1 else 1.0)
        wr = max(float(E[right_idx] - peak_ref), float(np.nanmedian(np.diff(E))) if E.size > 1 else 1.0)
        roi_min = float(peak_ref - float(left_expand) * wl)
        roi_max = float(peak_ref + float(right_expand) * wr)

    if roi_max <= roi_min:
        roi_min = float(peak_center_used - 0.5 * min_width)
        roi_max = float(peak_center_used + 0.5 * min_width)
    width = float(roi_max - roi_min)
    if width < float(min_width):
        c = 0.5 * (roi_min + roi_max)
        roi_min = c - 0.5 * float(min_width)
        roi_max = c + 0.5 * float(min_width)
    width = float(roi_max - roi_min)
    if width > float(max_width):
        roi_min = float(peak_center_used - 0.4 * float(max_width))
        roi_max = float(peak_center_used + 0.6 * float(max_width))
    roi_min = max(float(roi_min), float(np.nanmin(E)))
    roi_max = min(float(roi_max), float(np.nanmax(E)))
    if roi_max <= roi_min:
        raise RuntimeError("Auto ROI failed to produce a valid range.")
    return {
        "fit_e_min": float(roi_min),
        "fit_e_max": float(roi_max),
        "peak_center": float(peak_center_used),
        "peak_mode": peak_mode_used,
        "background": float(bkg),
        "height": float(max(height, 0.0)),
        "left_level": float(left_level),
        "right_level": float(right_level),
        "left_expand": float(left_expand),
        "right_expand": float(right_expand),
        "min_width": float(min_width),
        "max_width": float(max_width),
    }


def _fit_peak(
    E_full,
    S_full,
    fit_e_min,
    fit_e_max,
    mode,
    peak_guesses=None,
    linear=False,
    wls=False,
    regular_options=None,
    curve_e_min=None,
    curve_e_max=None,
):
    from .spectrum_fit_models import fit_peak_model

    E_full = np.asarray(E_full, dtype=float)
    S_full = np.asarray(S_full, dtype=float)
    m_win = np.isfinite(E_full) & np.isfinite(S_full) & (E_full >= fit_e_min) & (E_full <= fit_e_max)
    E_win = E_full[m_win]
    S_win = S_full[m_win]
    if E_win.size == 0 or float(np.sum(S_win)) <= 0:
        raise RuntimeError("No data in the selected fit window.")

    # Fit curve range is independent from the data ROI.  The default UI value
    # 0/0 means draw the fitted curve only over the actual fit range.
    try:
        cmin = float(curve_e_min)
        cmax = float(curve_e_max)
    except Exception:
        cmin = float("nan")
        cmax = float("nan")
    if not np.isfinite(cmin) or not np.isfinite(cmax) or cmax <= cmin:
        cmin = float(fit_e_min)
        cmax = float(fit_e_max)
    m_curve = np.isfinite(E_full) & (E_full >= cmin) & (E_full <= cmax)
    if not np.any(m_curve):
        m_curve = m_win.copy()
        cmin = float(fit_e_min)
        cmax = float(fit_e_max)
    E_curve = E_full[m_curve]

    mode = int(mode)
    model_result = fit_peak_model(
        E_win,
        S_win,
        float(fit_e_min),
        float(fit_e_max),
        mode,
        peak_guesses=peak_guesses or [],
        linear=bool(linear),
        wls=bool(wls),
        regular_options=regular_options or {},
        curve_x=E_curve,
    )
    peaks = model_result["peaks"]
    y_fit = np.full_like(E_full, np.nan, dtype=float)
    y_curve = model_result.get("y_curve")
    if y_curve is None:
        y_curve = model_result["y_win"]
        m_curve = m_win
        E_curve = E_win
    y_fit[m_curve] = np.asarray(y_curve, dtype=float)

    if mode == 2:
        mean = np.array([peaks[0]["mu"]], dtype=float)
        rms = np.array([peaks[0]["sigmaL"], peaks[0]["sigmaR"]], dtype=float)
    else:
        mean = np.array([p["mu"] for p in peaks], dtype=float)
        rms = np.array([p["sigma"] for p in peaks], dtype=float)
    rb = rms / np.resize(mean, rms.size) * 100.0
    return {
        "peaks": peaks,
        "mean": mean,
        "rms": rms,
        "rb": rb,
        "y_fit": y_fit,
        # Candidate boundaries can differ slightly from the actual bin centers
        # used by the fit.  Expose the real selected data window so scan result
        # messages can report the range that produced each fitted RB.
        "fit_e_min_used": float(np.nanmin(E_win)),
        "fit_e_max_used": float(np.nanmax(E_win)),
        "fit_n_points": int(E_win.size),
        "fit_e_min_candidate": float(fit_e_min),
        "fit_e_max_candidate": float(fit_e_max),
        "fit_curve_e_min_used": float(np.nanmin(E_curve)),
        "fit_curve_e_max_used": float(np.nanmax(E_curve)),
        "fit_curve_e_min_candidate": float(cmin),
        "fit_curve_e_max_candidate": float(cmax),
        "bg_x0": float(model_result.get("bg_x0", float("nan"))),
        "bg_params": model_result.get("bg_params"),
        "regularization": model_result.get("regularization", {"enabled": False}),
        "linear": bool(linear),
        "wls": bool(wls),
        "mode": mode,
    }


def _is_ch3_channel(ch_source: Any) -> bool:
    try:
        return int(ch_source) == 3
    except Exception:
        return False


def _ch3_delta_e_over_e_percent_from_fit_rb(fit_rb_percent: np.ndarray) -> np.ndarray:
    """Return the CH3-specific Delta E/E (%) from fitted RB (%).

    For CH3, the dashboard uses the detector/channel-specific empirical
    conversion requested for VIGAS analysis:
        Delta E/E = 0.06275*x^2 + 1.435*x + 0.06217,
    where x is the fitted RB (%) = sigma / mu * 100.
    """
    x = np.asarray(fit_rb_percent, dtype=float)
    out = np.full(x.shape, np.nan, dtype=float)
    valid = np.isfinite(x)
    out[valid] = 0.06275 * x[valid] ** 2 + 1.435 * x[valid] + 0.06217
    return out


def _incident_energy_rb(fit_mean, fit_rms, theta_deg, ch_source: Any = None):
    fit_mean = np.asarray(fit_mean, dtype=float).ravel()
    fit_rms = np.asarray(fit_rms, dtype=float).ravel()
    theta_deg = np.asarray(theta_deg, dtype=float).ravel()
    if fit_mean.size == 0:
        return np.asarray([]), np.asarray([])
    if theta_deg.size == 0:
        theta_deg = np.full(fit_mean.shape, 30.0)
    elif theta_deg.size == 1 and fit_mean.size > 1:
        theta_deg = np.full(fit_mean.shape, theta_deg[0])
    elif theta_deg.size != fit_mean.size:
        theta_deg = np.resize(theta_deg, fit_mean.size)
    den = 1.0 - fit_mean / ME_C2_KEV * (1.0 - np.cos(np.deg2rad(theta_deg)))
    E_inc = np.full(fit_mean.shape, np.nan)
    valid = np.isfinite(fit_mean) & np.isfinite(den) & (fit_mean > 0) & (den > 0)
    E_inc[valid] = fit_mean[valid] / den[valid]

    mean_rb = np.resize(fit_mean, fit_rms.size)
    E_rb = np.full(fit_rms.shape, np.nan)
    valid_rb = np.isfinite(mean_rb) & np.isfinite(fit_rms) & (mean_rb > 0)

    if _is_ch3_channel(ch_source):
        fit_rb_percent = np.full(fit_rms.shape, np.nan, dtype=float)
        fit_rb_percent[valid_rb] = np.abs(fit_rms[valid_rb]) / mean_rb[valid_rb] * 100.0
        return E_inc, _ch3_delta_e_over_e_percent_from_fit_rb(fit_rb_percent)

    einc_rb = np.resize(E_inc, fit_rms.size)
    valid_rb &= np.isfinite(einc_rb)
    if np.any(valid_rb):
        CE = -0.2158e-7 * einc_rb[valid_rb] ** 2 + 0.004973 * einc_rb[valid_rb] + 0.2001
        CE = CE / mean_rb[valid_rb]
        inside = (einc_rb[valid_rb] ** 2 / mean_rb[valid_rb] ** 2) * ((fit_rms[valid_rb] ** 2 / mean_rb[valid_rb] ** 2) - CE ** 2)
        good = np.isfinite(inside) & (inside >= 0)
        tmp = np.full(inside.shape, np.nan)
        tmp[good] = np.sqrt(inside[good]) * 100.0
        E_rb[valid_rb] = tmp
    return E_inc, E_rb
