from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .spectrum_regularization import calc_fit_rb_percent, regularize_peak_params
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


ME_C2_KEV = 510.9989461


def calc_incident_energy_rb_percent(mu: float, sigma: float, theta_deg: float = 30.0) -> tuple[float, float]:
    """Return incident energy and bandwidth (%) using the dashboard formula.

    This helper is used by the dashboard Calculation Results logic.
    Regularized EMG fitting uses calc_fit_rb_percent() instead, so the
    regularization target is the fitted RB rather than the scattering-derived
    Delta E/E.
    """
    mu = float(mu)
    sigma = abs(float(sigma))
    theta = float(theta_deg)
    den = 1.0 - mu / ME_C2_KEV * (1.0 - np.cos(np.deg2rad(theta)))
    if not np.isfinite(den) or den <= 0.0 or not np.isfinite(mu) or mu <= 0.0:
        return float("nan"), float("nan")
    e_inc = mu / den
    ce = -0.2158e-7 * e_inc ** 2 + 0.004973 * e_inc + 0.2001
    ce = ce / mu
    inside = (e_inc ** 2 / mu ** 2) * ((sigma ** 2 / mu ** 2) - ce ** 2)
    if not np.isfinite(inside) or inside < 0.0:
        return float(e_inc), float("nan")
    return float(e_inc), float(np.sqrt(inside) * 100.0)





@dataclass(frozen=True)
class FitWindowEstimates:
    total: float
    mu0: float
    sigma0: float
    A0: float
    p0_0: float
    p1_0: float
    x0: float
    binw: float


def _curve_fit_quiet(*args, **kwargs):
    """Run scipy curve_fit while suppressing covariance-estimation warnings."""
    if curve_fit is None:
        raise RuntimeError("scipy is not installed. Install requirements.txt first.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", OptimizeWarning)
        return curve_fit(*args, **kwargs)


def estimate_fit_window(E_win: np.ndarray, S_win: np.ndarray) -> FitWindowEstimates:
    w = np.clip(S_win, 0.0, None)
    total = float(np.sum(w))
    if total <= 0:
        raise RuntimeError("No positive counts in the selected fit window.")
    mu0 = float(np.sum(E_win * w) / total)
    sigma0 = float(np.sqrt(max(np.sum(w * (E_win - mu0) ** 2) / total, 1e-6)))
    A0 = float(np.max(S_win))
    p0_0 = float(np.percentile(S_win, 10))
    p1_0 = float((S_win[-1] - S_win[0]) / (E_win[-1] - E_win[0])) if E_win.size > 1 else 0.0
    x0 = float(0.5 * (float(np.nanmin(E_win)) + float(np.nanmax(E_win))))
    binw = float(np.median(np.diff(E_win))) if E_win.size > 1 else 1.0
    return FitWindowEstimates(total=total, mu0=mu0, sigma0=sigma0, A0=A0, p0_0=p0_0, p1_0=p1_0, x0=x0, binw=binw)


def make_model_functions(x0: float, binw: float) -> dict[str, Any]:
    def gauss(x, A, mu, sigma):
        return A * np.exp(-0.5 * ((x - mu) / sigma) ** 2)

    def linear_bg(x, p0, p1):
        return p0 + p1 * (x - x0)

    def gauss_model(x, A, mu, sigma):
        return gauss(x, A, mu, sigma)

    def gauss_lin_model(x, A, mu, sigma, p0, p1):
        return gauss(x, A, mu, sigma) + linear_bg(x, p0, p1)

    def split_gauss_model(x, A, mu, sigma_L, sigma_R):
        return np.where(x < mu, gauss(x, A, mu, sigma_L), gauss(x, A, mu, sigma_R))

    def split_gauss_lin_model(x, A, mu, sigma_L, sigma_R, p0, p1):
        return split_gauss_model(x, A, mu, sigma_L, sigma_R) + linear_bg(x, p0, p1)

    def emg_left_pdf(x, mu, sigma, tau):
        if erfc is None or erfcx is None:
            raise RuntimeError("scipy.special.erfc/erfcx is unavailable.")
        x_arr = np.asarray(x, dtype=float)
        sigma = float(np.clip(sigma, 1e-12, None))
        tau = float(np.clip(tau, 1e-12, None))
        dx = x_arr - mu
        z = (dx + (sigma * sigma) / tau) / (np.sqrt(2.0) * sigma)
        a = (sigma * sigma) / (2.0 * tau * tau) + dx / tau
        out = np.empty_like(x_arr, dtype=float)
        m_pos = z >= 0.0
        if np.any(m_pos):
            out[m_pos] = np.exp(-0.5 * (dx[m_pos] / sigma) ** 2) * erfcx(z[m_pos])
        if np.any(~m_pos):
            out[~m_pos] = np.exp(np.clip(a[~m_pos], -745.0, 700.0)) * erfc(z[~m_pos])
        out = out / (2.0 * tau)
        return np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)

    def emg_model(x, N, mu, sigma, tau):
        return N * emg_left_pdf(x, mu, sigma, tau) * binw

    def emg_lin_model(x, N, mu, sigma, tau, p0, p1):
        return emg_model(x, N, mu, sigma, tau) + linear_bg(x, p0, p1)

    return {
        "gauss_model": gauss_model,
        "gauss_lin_model": gauss_lin_model,
        "split_gauss_model": split_gauss_model,
        "split_gauss_lin_model": split_gauss_lin_model,
        "emg_model": emg_model,
        "emg_lin_model": emg_lin_model,
    }


def fit_peak_model(
    E_win: np.ndarray,
    S_win: np.ndarray,
    fit_e_min: float,
    fit_e_max: float,
    mode: int,
    *,
    peak_guesses: list[float] | tuple[float, ...] | None = None,
    linear: bool = False,
    wls: bool = False,
    regular_options: dict[str, Any] | None = None,
    curve_x: np.ndarray | None = None,
) -> dict[str, Any]:
    if curve_fit is None:
        raise RuntimeError("scipy is not installed. Install requirements.txt first.")

    estimates = estimate_fit_window(E_win, S_win)
    sigma_y = np.sqrt(np.clip(S_win, 1.0, None)) if wls else None
    models = make_model_functions(estimates.x0, estimates.binw)
    bg_params = None
    mode = int(mode)
    curve_x_arr = None if curve_x is None else np.asarray(curve_x, dtype=float)
    curve_model = None
    curve_params = None
    regular_options = dict(regular_options or {})
    regular_report = {"enabled": False}

    def _regularize_peak_params(
        initial_params: Any,
        lower_bounds: Any,
        upper_bounds: Any,
        model_func: Any,
        *,
        mu_index: int,
        sigma_indices: list[int] | tuple[int, ...],
        tau_index: int | None = None,
        constraint_mode: str = "emg",
        rb_source: str = "fit_sigma_over_mu",
    ) -> np.ndarray:
        nonlocal regular_report
        result = regularize_peak_params(
            initial_params=initial_params,
            lower_bounds=lower_bounds,
            upper_bounds=upper_bounds,
            model_func=model_func,
            e_win=E_win,
            s_win=S_win,
            estimates=estimates,
            wls=bool(wls),
            regular_options=regular_options,
            mu_index=mu_index,
            sigma_indices=sigma_indices,
            tau_index=tau_index,
            constraint_mode=constraint_mode,
            rb_source=rb_source,
        )
        regular_report = result.report
        return result.params

    if mode == 0:  # Gauss
        if linear:
            lower = [0, fit_e_min, 1e-6, -np.inf, -np.inf]
            upper = [np.inf, fit_e_max, np.inf, np.inf, np.inf]
            popt, _ = _curve_fit_quiet(
                models["gauss_lin_model"], E_win, S_win,
                p0=[estimates.A0, estimates.mu0, estimates.sigma0, estimates.p0_0, estimates.p1_0],
                sigma=sigma_y,
                bounds=(lower, upper),
                maxfev=20000,
            )
            popt = _regularize_peak_params(popt, lower, upper, models["gauss_lin_model"], mu_index=1, sigma_indices=[2], constraint_mode="gauss", rb_source="fit_sigma_over_mu")
            A, mu, sigma, bg0, bg1 = popt
            bg_params = {"bg0": float(bg0), "bg1": float(bg1), "bg_x0": float(estimates.x0)}
            peaks = [{"A": float(A), "mu": float(mu), "sigma": float(abs(sigma)), **bg_params}]
            y_win = models["gauss_lin_model"](E_win, *popt)
            curve_model = models["gauss_lin_model"]
            curve_params = popt
        else:
            lower = [0, fit_e_min, 1e-6]
            upper = [np.inf, fit_e_max, np.inf]
            popt, _ = _curve_fit_quiet(
                models["gauss_model"], E_win, S_win,
                p0=[estimates.A0, estimates.mu0, estimates.sigma0],
                sigma=sigma_y,
                bounds=(lower, upper),
                maxfev=20000,
            )
            popt = _regularize_peak_params(popt, lower, upper, models["gauss_model"], mu_index=1, sigma_indices=[2], constraint_mode="gauss", rb_source="fit_sigma_over_mu")
            A, mu, sigma = popt
            peaks = [{"A": float(A), "mu": float(mu), "sigma": float(abs(sigma))}]
            y_win = models["gauss_model"](E_win, *popt)
            curve_model = models["gauss_model"]
            curve_params = popt

    elif mode == 2:  # SplitG
        if linear:
            lower = [0, fit_e_min, 1e-6, 1e-6, -np.inf, -np.inf]
            upper = [np.inf, fit_e_max, np.inf, np.inf, np.inf, np.inf]
            popt, _ = _curve_fit_quiet(
                models["split_gauss_lin_model"], E_win, S_win,
                p0=[estimates.A0, estimates.mu0, estimates.sigma0, estimates.sigma0, estimates.p0_0, estimates.p1_0],
                sigma=sigma_y,
                bounds=(lower, upper),
                maxfev=40000,
            )
            popt = _regularize_peak_params(popt, lower, upper, models["split_gauss_lin_model"], mu_index=1, sigma_indices=[2, 3], constraint_mode="split", rb_source="fit_max_sigma_over_mu")
            A, mu, sigma_L, sigma_R, bg0, bg1 = popt
            bg_params = {"bg0": float(bg0), "bg1": float(bg1), "bg_x0": float(estimates.x0)}
            peaks = [{"A": float(A), "mu": float(mu), "sigmaL": float(abs(sigma_L)), "sigmaR": float(abs(sigma_R)), **bg_params}]
            y_win = models["split_gauss_lin_model"](E_win, *popt)
            curve_model = models["split_gauss_lin_model"]
            curve_params = popt
        else:
            lower = [0, fit_e_min, 1e-6, 1e-6]
            upper = [np.inf, fit_e_max, np.inf, np.inf]
            popt, _ = _curve_fit_quiet(
                models["split_gauss_model"], E_win, S_win,
                p0=[estimates.A0, estimates.mu0, estimates.sigma0, estimates.sigma0],
                sigma=sigma_y,
                bounds=(lower, upper),
                maxfev=40000,
            )
            popt = _regularize_peak_params(popt, lower, upper, models["split_gauss_model"], mu_index=1, sigma_indices=[2, 3], constraint_mode="split", rb_source="fit_max_sigma_over_mu")
            A, mu, sigma_L, sigma_R = popt
            peaks = [{"A": float(A), "mu": float(mu), "sigmaL": float(abs(sigma_L)), "sigmaR": float(abs(sigma_R))}]
            y_win = models["split_gauss_model"](E_win, *popt)
            curve_model = models["split_gauss_model"]
            curve_params = popt

    elif mode == 3:  # EMG
        N0 = max(estimates.total - estimates.p0_0 * E_win.size, 1.0)
        tau0 = max(2.0 * estimates.sigma0, 1e-3)
        if linear:
            base_p0 = [N0, estimates.mu0, estimates.sigma0, tau0, estimates.p0_0, estimates.p1_0]
            lower = [0, fit_e_min, 1e-6, 1e-6, -np.inf, -np.inf]
            upper = [np.inf, fit_e_max, np.inf, np.inf, np.inf, np.inf]
            popt, _ = _curve_fit_quiet(
                models["emg_lin_model"], E_win, S_win,
                p0=base_p0,
                sigma=sigma_y,
                bounds=(lower, upper),
                maxfev=80000,
            )
        else:
            base_p0 = [N0, estimates.mu0, estimates.sigma0, tau0]
            lower = [0, fit_e_min, 1e-6, 1e-6]
            upper = [np.inf, fit_e_max, np.inf, np.inf]
            popt, _ = _curve_fit_quiet(
                models["emg_model"], E_win, S_win,
                p0=base_p0,
                sigma=sigma_y,
                bounds=(lower, upper),
                maxfev=80000,
            )

        model_func = models["emg_lin_model"] if linear else models["emg_model"]
        popt = _regularize_peak_params(
            popt,
            lower,
            upper,
            model_func,
            mu_index=1,
            sigma_indices=[2],
            tau_index=3,
            constraint_mode="emg",
            rb_source="fit_sigma_over_mu",
        )

        if linear:
            N, mu, sigma, tau, bg0, bg1 = popt
            bg_params = {"bg0": float(bg0), "bg1": float(bg1), "bg_x0": float(estimates.x0)}
            peaks = [{"N": float(N), "mu": float(mu), "sigma": float(abs(sigma)), "tau": float(abs(tau)), **bg_params}]
            y_win = models["emg_lin_model"](E_win, *popt)
            curve_model = models["emg_lin_model"]
            curve_params = popt
        else:
            N, mu, sigma, tau = popt
            peaks = [{"N": float(N), "mu": float(mu), "sigma": float(abs(sigma)), "tau": float(abs(tau))}]
            y_win = models["emg_model"](E_win, *popt)
            curve_model = models["emg_model"]
            curve_params = popt
    else:
        raise RuntimeError(f"Unknown fit mode: {mode}")

    y_curve = None
    if curve_x_arr is not None and curve_model is not None and curve_params is not None:
        y_curve = curve_model(curve_x_arr, *curve_params)

    return {
        "peaks": peaks,
        "y_win": y_win,
        "y_curve": y_curve,
        "bg_params": bg_params,
        "bg_x0": estimates.x0,
        "regularization": regular_report,
    }
