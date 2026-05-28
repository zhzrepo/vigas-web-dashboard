from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

try:
    from scipy.optimize import least_squares  # type: ignore
except Exception:  # pragma: no cover - optional runtime dependency
    least_squares = None

from .common import as_float, clean_str


VALID_REGULAR_MODES = {0: "gauss", 2: "split", 3: "emg"}


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    if isinstance(value, (int, float, np.integer, np.floating)):
        try:
            if not np.isfinite(float(value)):
                return bool(default)
            return bool(float(value))
        except Exception:
            return bool(default)
    text = clean_str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "y"}:
        return True
    if text in {"0", "false", "no", "off", "n"}:
        return False
    return bool(default)


def _parse_float_array(value: Any) -> list[float]:
    if isinstance(value, (list, tuple, np.ndarray)):
        out: list[float] = []
        for item in value:
            try:
                out.append(float(item))
            except Exception:
                out.append(float("nan"))
        return out
    text = clean_str(value)
    if not text:
        return []
    text = text.replace(";", ",").replace("，", ",")
    parts: list[str] = []
    for chunk in text.split(","):
        parts.extend(p for p in chunk.split() if p)
    out = []
    for part in parts:
        try:
            out.append(float(part))
        except Exception:
            pass
    return out


def _finite_nonnegative(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except Exception:
        return float(default)
    if not np.isfinite(out):
        return float(default)
    return max(float(out), 0.0)


def _finite_float(value: Any, default: float) -> float:
    try:
        out = float(value)
    except Exception:
        return float(default)
    return float(out) if np.isfinite(out) else float(default)


def _positive_or_default(value: Any, default: float) -> float:
    out = _finite_nonnegative(value, default)
    return float(out if out > 0.0 else default)


def calc_fit_rb_percent(mu: float, sigma: float) -> float:
    """Return fitted relative bandwidth RB (%) = abs(sigma) / mu * 100."""
    mu = float(mu)
    sigma = abs(float(sigma))
    if not np.isfinite(mu) or not np.isfinite(sigma) or mu <= 0.0:
        return float("nan")
    return float(sigma / mu * 100.0)


def build_regular_options_from_raw(
    raw: dict[str, Any],
    *,
    mode: int,
    mu_peak: float,
    theta_deg: float | None = None,
    enabled_key: str = "fit_regular",
    prefix: str = "fit_regular_",
) -> dict[str, Any]:
    """Build one regularization option dict for both single Fit and Scan.

    The UI field names stay unchanged.  Mode-specific behavior is centralized:
    Gauss uses shared RB constraints, SplitG uses independent left/right RB
    constraints, and EMG additionally enables tau/sigma constraints.
    """
    mode = int(mode)
    if mode not in VALID_REGULAR_MODES:
        raise RuntimeError(f"Unknown fit mode: {mode}")

    if theta_deg is None:
        theta_values = _parse_float_array(raw.get("theta_deg", "30.0")) or [30.0]
        theta_value = float(theta_values[0]) if theta_values else 30.0
    else:
        theta_value = _finite_float(theta_deg, 30.0)
    if not np.isfinite(theta_value):
        theta_value = 30.0

    mu_value = _finite_float(mu_peak, 0.0)
    regular_uses_tau = mode == 3
    return {
        "enabled": bool(_as_bool(raw.get(enabled_key, False), default=False) and mode in VALID_REGULAR_MODES),
        "constraint_mode": VALID_REGULAR_MODES[mode],
        "theta_deg": float(theta_value),
        # Gauss and EMG use the shared RB (%) constraints; EMG also adds tau/sigma.
        "rb_center": as_float(raw, f"{prefix}rb_center", 1.15),
        "rb_min": as_float(raw, f"{prefix}rb_min", 0.9),
        "rb_max": as_float(raw, f"{prefix}rb_max", 1.4),
        "lambda_center": as_float(raw, f"{prefix}lambda_center", 10.0),
        "lambda_band": as_float(raw, f"{prefix}lambda_band", 0.0),
        "lambda_tau": as_float(raw, f"{prefix}lambda_tau", 30.0) if regular_uses_tau else 0.0,
        "tau_sigma_max": as_float(raw, f"{prefix}tau_sigma_max", 20.0) if regular_uses_tau else 0.0,
        # SplitG uses independent left/right RB (%) constraints.
        "rb_l_center": as_float(raw, f"{prefix}rb_l_center", 1.15),
        "rb_l_min": as_float(raw, f"{prefix}rb_l_min", 0.9),
        "rb_l_max": as_float(raw, f"{prefix}rb_l_max", 1.4),
        "lambda_rb_l_center": as_float(raw, f"{prefix}lambda_rb_l_center", 10.0),
        "lambda_rb_l_band": as_float(raw, f"{prefix}lambda_rb_l_band", 0.0),
        "rb_r_center": as_float(raw, f"{prefix}rb_r_center", 1.15),
        "rb_r_min": as_float(raw, f"{prefix}rb_r_min", 0.9),
        "rb_r_max": as_float(raw, f"{prefix}rb_r_max", 1.4),
        "lambda_rb_r_center": as_float(raw, f"{prefix}lambda_rb_r_center", 10.0),
        "lambda_rb_r_band": as_float(raw, f"{prefix}lambda_rb_r_band", 0.0),
        "lambda_mu": as_float(raw, f"{prefix}lambda_mu", 1.0),
        "mu_width": as_float(raw, f"{prefix}mu_width", 0.0),
        "mu_peak": float(mu_value),
    }


@dataclass(frozen=True)
class RegularizedFitResult:
    params: np.ndarray
    report: dict[str, Any]


def regularize_peak_params(
    *,
    initial_params: Any,
    lower_bounds: Any,
    upper_bounds: Any,
    model_func: Callable[..., np.ndarray],
    e_win: np.ndarray,
    s_win: np.ndarray,
    estimates: Any,
    wls: bool,
    regular_options: dict[str, Any] | None,
    mu_index: int,
    sigma_indices: list[int] | tuple[int, ...],
    tau_index: int | None = None,
    constraint_mode: str = "emg",
    rb_source: str = "fit_sigma_over_mu",
) -> RegularizedFitResult:
    """Run the least-squares regularization pass after an initial peak fit."""
    params0 = np.asarray(initial_params, dtype=float)
    options = dict(regular_options or {})
    if not bool(options.get("enabled", False)):
        return RegularizedFitResult(params=params0, report={"enabled": False})
    if least_squares is None:
        raise RuntimeError("scipy.optimize.least_squares is unavailable.")

    constraint_mode = str(options.get("constraint_mode", constraint_mode) or constraint_mode).strip().lower()
    lambda_mu = _finite_nonnegative(options.get("lambda_mu", 1.0), 1.0)
    mu_peak = _finite_float(options.get("mu_peak", getattr(estimates, "mu0", 0.0)), getattr(estimates, "mu0", 0.0))
    s_mu = _finite_nonnegative(options.get("mu_width", 0.0), 0.0)
    if s_mu <= 0.0:
        s_mu = max(2.0 * float(getattr(estimates, "sigma0", 1.0)), 5.0 * float(getattr(estimates, "binw", 1.0)), 1e-6)

    e_win = np.asarray(e_win, dtype=float)
    s_win = np.asarray(s_win, dtype=float)
    if wls:
        data_scale = np.sqrt(np.clip(s_win, 1.0, None))
    else:
        amp_scale = max(float(getattr(estimates, "A0", 1.0)) - float(getattr(estimates, "p0_0", 0.0)), float(getattr(estimates, "A0", 1.0)), 1.0)
        data_scale = np.full_like(s_win, amp_scale, dtype=float)

    sigma_idx = [int(i) for i in sigma_indices]

    def primary_params(params: Any) -> tuple[float, float, float, list[float]]:
        arr = np.asarray(params, dtype=float)
        mu_val = float(arr[int(mu_index)])
        sig_vals = [abs(float(arr[i])) for i in sigma_idx if 0 <= i < arr.size]
        sigma_val = max(sig_vals) if sig_vals else float("nan")
        tau_val = float("nan") if tau_index is None else abs(float(arr[int(tau_index)]))
        return mu_val, sigma_val, tau_val, sig_vals

    def append_rb_constraint(
        reg_res: list[float],
        mu_value: float,
        sigma_value: float,
        *,
        center: float,
        rb_min: float,
        rb_max: float,
        lambda_center: float,
        lambda_band: float,
    ) -> float:
        rb_value = calc_fit_rb_percent(mu_value, sigma_value)
        if not np.isfinite(rb_value):
            rb_value = 1e6
        if lambda_center > 0.0:
            reg_res.append(np.sqrt(lambda_center) * (rb_value - center))
        if lambda_band > 0.0:
            reg_res.append(np.sqrt(lambda_band) * max(0.0, rb_min - rb_value))
            reg_res.append(np.sqrt(lambda_band) * max(0.0, rb_value - rb_max))
        return float(rb_value)

    def residual_vector(params: Any) -> np.ndarray:
        y_model = model_func(e_win, *params)
        data_res = (s_win - y_model) / data_scale
        if not np.all(np.isfinite(data_res)):
            data_res = np.nan_to_num(data_res, nan=1e6, posinf=1e6, neginf=-1e6)
        mu_val, sigma_val, tau_val, sigmas = primary_params(params)
        reg_res: list[float] = []

        if constraint_mode == "gauss":
            append_rb_constraint(
                reg_res,
                mu_val,
                sigma_val,
                center=_positive_or_default(options.get("rb_center", 1.15), 1.15),
                rb_min=_positive_or_default(options.get("rb_min", 0.9), 0.9),
                rb_max=_positive_or_default(options.get("rb_max", 1.4), 1.4),
                lambda_center=_finite_nonnegative(options.get("lambda_center", 10.0), 10.0),
                lambda_band=_finite_nonnegative(options.get("lambda_band", 0.0), 0.0),
            )
        elif constraint_mode == "split":
            sig_l = sigmas[0] if len(sigmas) >= 1 else float("nan")
            sig_r = sigmas[1] if len(sigmas) >= 2 else float("nan")
            append_rb_constraint(
                reg_res,
                mu_val,
                sig_l,
                center=_positive_or_default(options.get("rb_l_center", 1.15), 1.15),
                rb_min=_positive_or_default(options.get("rb_l_min", 0.9), 0.9),
                rb_max=_positive_or_default(options.get("rb_l_max", 1.4), 1.4),
                lambda_center=_finite_nonnegative(options.get("lambda_rb_l_center", 10.0), 10.0),
                lambda_band=_finite_nonnegative(options.get("lambda_rb_l_band", 0.0), 0.0),
            )
            append_rb_constraint(
                reg_res,
                mu_val,
                sig_r,
                center=_positive_or_default(options.get("rb_r_center", 1.15), 1.15),
                rb_min=_positive_or_default(options.get("rb_r_min", 0.9), 0.9),
                rb_max=_positive_or_default(options.get("rb_r_max", 1.4), 1.4),
                lambda_center=_finite_nonnegative(options.get("lambda_rb_r_center", 10.0), 10.0),
                lambda_band=_finite_nonnegative(options.get("lambda_rb_r_band", 0.0), 0.0),
            )
        else:
            rb = append_rb_constraint(
                reg_res,
                mu_val,
                sigma_val,
                center=_positive_or_default(options.get("rb_center", 1.15), 1.15),
                rb_min=_positive_or_default(options.get("rb_min", 0.9), 0.9),
                rb_max=_positive_or_default(options.get("rb_max", 1.4), 1.4),
                lambda_center=_finite_nonnegative(options.get("lambda_center", 10.0), 10.0),
                lambda_band=_finite_nonnegative(options.get("lambda_band", 0.0), 0.0),
            )
            del rb
            tau_constraint_enabled = tau_index is not None
            lambda_tau = _finite_nonnegative(options.get("lambda_tau", 30.0), 30.0) if tau_constraint_enabled else 0.0
            tau_sigma_max = _finite_nonnegative(options.get("tau_sigma_max", 20.0), 20.0) if tau_constraint_enabled else np.inf
            if tau_sigma_max <= 0.0:
                tau_sigma_max = np.inf
            if tau_index is not None and lambda_tau > 0.0 and np.isfinite(tau_sigma_max):
                reg_res.append(np.sqrt(lambda_tau) * max(0.0, tau_val / max(sigma_val, 1e-12) - tau_sigma_max))

        if lambda_mu > 0.0:
            reg_res.append(np.sqrt(lambda_mu) * (mu_val - mu_peak) / max(s_mu, 1e-12))
        if reg_res:
            return np.concatenate([data_res, np.asarray(reg_res, dtype=float)])
        return data_res

    opt = least_squares(
        residual_vector,
        params0,
        bounds=(np.asarray(lower_bounds, dtype=float), np.asarray(upper_bounds, dtype=float)),
        loss=str(options.get("loss", "soft_l1") or "soft_l1"),
        f_scale=1.0,
        max_nfev=int(options.get("max_nfev", 5000) or 5000),
    )
    out = np.asarray(opt.x, dtype=float)
    mu_val, sigma_val, tau_val, sigmas = primary_params(out)
    rb_reg = calc_fit_rb_percent(mu_val, sigma_val)
    tau_sigma = float("nan")
    if tau_index is not None and np.isfinite(tau_val) and np.isfinite(sigma_val) and sigma_val > 0:
        tau_sigma = float(tau_val / max(sigma_val, 1e-12))

    report: dict[str, Any] = {
        "enabled": True,
        "constraint_mode": constraint_mode,
        "success": bool(opt.success),
        "status": int(opt.status),
        "message": str(opt.message),
        "rb_percent": float(rb_reg),
        "rb_source": str(rb_source),
        "lambda_mu": float(lambda_mu),
        "mu_peak": float(mu_peak),
        "mu_width": float(s_mu),
        "penalty_mu": float(((mu_val - mu_peak) / max(s_mu, 1e-12)) ** 2),
        "cost": float(opt.cost),
        "nfev": int(opt.nfev),
    }

    if constraint_mode == "gauss":
        rb_center = _positive_or_default(options.get("rb_center", 1.15), 1.15)
        rb_min = _positive_or_default(options.get("rb_min", 0.9), 0.9)
        rb_max = _positive_or_default(options.get("rb_max", 1.4), 1.4)
        report.update({
            "sigma": float(sigma_val),
            "rb_center": float(rb_center),
            "rb_min": float(rb_min),
            "rb_max": float(rb_max),
            "lambda_center": float(_finite_nonnegative(options.get("lambda_center", 10.0), 10.0)),
            "lambda_band": float(_finite_nonnegative(options.get("lambda_band", 0.0), 0.0)),
            "penalty_center": float((rb_reg - rb_center) ** 2) if np.isfinite(rb_reg) else float("nan"),
            "penalty_band_low": float(max(0.0, rb_min - rb_reg) ** 2) if np.isfinite(rb_reg) else float("nan"),
            "penalty_band_high": float(max(0.0, rb_reg - rb_max) ** 2) if np.isfinite(rb_reg) else float("nan"),
        })
    elif constraint_mode == "split":
        sig_l = sigmas[0] if len(sigmas) >= 1 else float("nan")
        sig_r = sigmas[1] if len(sigmas) >= 2 else float("nan")
        rb_l = calc_fit_rb_percent(mu_val, sig_l)
        rb_r = calc_fit_rb_percent(mu_val, sig_r)
        rb_l_center = _positive_or_default(options.get("rb_l_center", 1.15), 1.15)
        rb_l_min = _positive_or_default(options.get("rb_l_min", 0.9), 0.9)
        rb_l_max = _positive_or_default(options.get("rb_l_max", 1.4), 1.4)
        rb_r_center = _positive_or_default(options.get("rb_r_center", 1.15), 1.15)
        rb_r_min = _positive_or_default(options.get("rb_r_min", 0.9), 0.9)
        rb_r_max = _positive_or_default(options.get("rb_r_max", 1.4), 1.4)
        report.update({
            "sigma_l": float(sig_l),
            "sigma_r": float(sig_r),
            "rb_l_percent": float(rb_l),
            "rb_r_percent": float(rb_r),
            "rb_l_center": float(rb_l_center),
            "rb_l_min": float(rb_l_min),
            "rb_l_max": float(rb_l_max),
            "lambda_rb_l_center": float(_finite_nonnegative(options.get("lambda_rb_l_center", 10.0), 10.0)),
            "lambda_rb_l_band": float(_finite_nonnegative(options.get("lambda_rb_l_band", 0.0), 0.0)),
            "rb_r_center": float(rb_r_center),
            "rb_r_min": float(rb_r_min),
            "rb_r_max": float(rb_r_max),
            "lambda_rb_r_center": float(_finite_nonnegative(options.get("lambda_rb_r_center", 10.0), 10.0)),
            "lambda_rb_r_band": float(_finite_nonnegative(options.get("lambda_rb_r_band", 0.0), 0.0)),
            "penalty_rb_l_center": float((rb_l - rb_l_center) ** 2) if np.isfinite(rb_l) else float("nan"),
            "penalty_rb_l_low": float(max(0.0, rb_l_min - rb_l) ** 2) if np.isfinite(rb_l) else float("nan"),
            "penalty_rb_l_high": float(max(0.0, rb_l - rb_l_max) ** 2) if np.isfinite(rb_l) else float("nan"),
            "penalty_rb_r_center": float((rb_r - rb_r_center) ** 2) if np.isfinite(rb_r) else float("nan"),
            "penalty_rb_r_low": float(max(0.0, rb_r_min - rb_r) ** 2) if np.isfinite(rb_r) else float("nan"),
            "penalty_rb_r_high": float(max(0.0, rb_r - rb_r_max) ** 2) if np.isfinite(rb_r) else float("nan"),
        })
    else:
        rb_center = _positive_or_default(options.get("rb_center", 1.15), 1.15)
        rb_min = _positive_or_default(options.get("rb_min", 0.9), 0.9)
        rb_max = _positive_or_default(options.get("rb_max", 1.4), 1.4)
        tau_constraint_enabled = tau_index is not None
        lambda_tau = _finite_nonnegative(options.get("lambda_tau", 30.0), 30.0) if tau_constraint_enabled else 0.0
        tau_sigma_max = _finite_nonnegative(options.get("tau_sigma_max", 20.0), 20.0) if tau_constraint_enabled else np.inf
        if tau_sigma_max <= 0.0:
            tau_sigma_max = np.inf
        report.update({
            "theta_deg": float(_finite_float(options.get("theta_deg", 30.0), 30.0)),
            "e_incident": float("nan"),
            "rb_center": float(rb_center),
            "rb_min": float(rb_min),
            "rb_max": float(rb_max),
            "lambda_center": float(_finite_nonnegative(options.get("lambda_center", 10.0), 10.0)),
            "lambda_band": float(_finite_nonnegative(options.get("lambda_band", 0.0), 0.0)),
            "lambda_tau": float(lambda_tau),
            "tau_constraint_enabled": bool(tau_constraint_enabled),
            "tau_sigma_max": float(tau_sigma_max) if np.isfinite(tau_sigma_max) else float("nan"),
            "tau_sigma": float(tau_sigma),
            "penalty_center": float((rb_reg - rb_center) ** 2) if np.isfinite(rb_reg) else float("nan"),
            "penalty_band_low": float(max(0.0, rb_min - rb_reg) ** 2) if np.isfinite(rb_reg) else float("nan"),
            "penalty_band_high": float(max(0.0, rb_reg - rb_max) ** 2) if np.isfinite(rb_reg) else float("nan"),
            "penalty_tau": float(max(0.0, tau_sigma - tau_sigma_max) ** 2) if (tau_index is not None and np.isfinite(tau_sigma) and np.isfinite(tau_sigma_max)) else 0.0,
        })
    return RegularizedFitResult(params=out, report=report)
