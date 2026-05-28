from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any

import numpy as np


DEFAULT_POLAR_DATA_TEXT = """deg(2min)\tch5\tch6\tch7\tch8
0\t587\t425\t740\t612
10\t459\t314\t744\t601
20\t368\t228\t833\t712
30\t281\t146\t921\t781
40\t223\t195\t935\t803
50\t300\t208\t953\t805
60\t445\t268\t764\t674
70\t566\t378\t728\t657
80\t673\t461\t782\t641
90\t619\t457\t808\t623
100\t517\t344\t871\t692
110\t365\t212\t901\t751
120\t268\t185\t908\t791
130\t181\t126\t890\t778
140\t289\t178\t872\t782
150\t434\t289\t806\t726
150\t428\t289\t785\t717
160\t504\t329\t655\t642
170\t575\t374\t641\t575"""

# Default detector azimuthal positions.  They are matched to the detector
# columns case-insensitively, so both CH5 and ch5 are accepted.
DEFAULT_DETECTOR_ANGLES_DEG = {
    "CH5": 0.0,
    "CH6": 180.0,
    "CH7": 90.0,
    "CH8": 270.0,
}
DEFAULT_DETECTOR_ANGLES_TEXT = "0 180 90 270"


def _split_table_line(line: str) -> list[str]:
    return [part for part in re.split(r"[\s,]+", line.strip()) if part]


def _parse_count_table(data_text: str) -> tuple[np.ndarray, list[str], dict[str, np.ndarray], dict[str, Any]]:
    lines = [line.strip() for line in str(data_text or "").splitlines() if line.strip()]
    if len(lines) < 2:
        raise ValueError("Polar data is empty. Paste a table with one angle column and at least one detector column.")

    headers = _split_table_line(lines[0])
    if len(headers) < 2:
        raise ValueError("The first row must contain an angle column and at least one detector column.")

    detectors = headers[1:]
    grouped: dict[float, np.ndarray] = defaultdict(lambda: np.zeros(len(detectors), dtype=float))
    raw_rows: list[dict[str, float]] = []
    skipped_lines: list[int] = []

    for line_no, line in enumerate(lines[1:], start=2):
        parts = _split_table_line(line)
        if len(parts) < len(headers):
            skipped_lines.append(line_no)
            continue
        try:
            alpha = float(parts[0])
            values = np.array([float(v) for v in parts[1:1 + len(detectors)]], dtype=float)
        except Exception:
            skipped_lines.append(line_no)
            continue
        if not np.all(np.isfinite(values)) or not math.isfinite(alpha):
            skipped_lines.append(line_no)
            continue
        grouped[alpha] += values
        raw_rows.append({"alpha_deg": alpha, **{det: float(values[i]) for i, det in enumerate(detectors)}})

    if not grouped:
        raise ValueError("No valid numeric rows were found in the Polar data table.")

    alpha_values = np.array(sorted(grouped.keys()), dtype=float)
    counts_by_detector = {
        det: np.array([grouped[alpha][i] for alpha in alpha_values], dtype=float)
        for i, det in enumerate(detectors)
    }

    total_counts = np.sum(np.column_stack([counts_by_detector[det] for det in detectors]), axis=1)
    if np.any(total_counts <= 0):
        raise ValueError("Every wave-plate angle must have a positive total detector count.")

    metadata = {
        "n_raw_rows": len(raw_rows),
        "n_combined_rows": int(len(alpha_values)),
        "skipped_lines": skipped_lines,
        "repeated_angles_combined": len(raw_rows) - len(alpha_values),
        "total_counts": total_counts.tolist(),
        "raw_rows": raw_rows,
    }
    return alpha_values, detectors, counts_by_detector, metadata


def _canonical_detector_name(name: str) -> str:
    return str(name).strip().upper()


def _parse_named_angle_tokens(angle_text: str) -> dict[str, float] | None:
    """Optionally parse tokens like CH5:0, CH6=180, CH7:90, CH8=270."""
    text = str(angle_text or "").strip()
    if not text:
        return None

    tokens = [tok for tok in re.split(r"[\s,;]+", text) if tok]
    named: dict[str, float] = {}
    saw_named_token = False

    for token in tokens:
        match = re.fullmatch(r"([^:=]+)[:=]([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)", token)
        if not match:
            continue
        saw_named_token = True
        named[_canonical_detector_name(match.group(1))] = float(match.group(2))

    return named if saw_named_token else None


def _parse_detector_angles(detectors: list[str], detector_angles_deg: Any = None) -> dict[str, float]:
    """
    Parse detector azimuthal positions in degrees.

    The Polar UI sends a text field whose numeric values are separated by spaces
    or commas.  Values are mapped to detector columns in the same order as the
    count table, for example:

        0 180 90 270

    For convenience, a dict or named text tokens like CH5:0, CH6:180 are also
    accepted.  Missing UI input falls back to DEFAULT_DETECTOR_ANGLES_DEG.
    """
    if not detectors:
        raise ValueError("No detector columns were found in the Polar data table.")

    # Explicit dict input, if the endpoint is called programmatically.
    if isinstance(detector_angles_deg, dict):
        angle_lookup = {_canonical_detector_name(k): float(v) for k, v in detector_angles_deg.items()}
        missing = [det for det in detectors if _canonical_detector_name(det) not in angle_lookup]
        if missing:
            raise ValueError(f"Missing detector azimuthal angles for: {missing}")
        return {det: angle_lookup[_canonical_detector_name(det)] for det in detectors}

    angle_text = str(detector_angles_deg or "").strip()

    # Optional named text input: CH5:0 CH6:180 CH7:90 CH8:270
    named_angles = _parse_named_angle_tokens(angle_text)
    if named_angles:
        missing = [det for det in detectors if _canonical_detector_name(det) not in named_angles]
        if missing:
            raise ValueError(f"Missing detector azimuthal angles for: {missing}")
        return {det: named_angles[_canonical_detector_name(det)] for det in detectors}

    # Normal UI input: values separated by spaces or commas, mapped by column order.
    if angle_text:
        parts = [part for part in re.split(r"[\s,]+", angle_text) if part]
        try:
            values = [float(part) for part in parts]
        except Exception as exc:
            raise ValueError("Detector position [deg] must contain numeric values separated by spaces or commas.") from exc

        if len(values) != len(detectors):
            raise ValueError(
                "Detector position [deg] must contain exactly one angle for each detector column "
                f"({len(detectors)} expected: {', '.join(detectors)}; {len(values)} provided)."
            )
        if not all(math.isfinite(v) for v in values):
            raise ValueError("Detector position [deg] contains non-finite values.")
        return {det: float(values[i]) for i, det in enumerate(detectors)}

    # Fallback defaults, case-insensitive detector-name matching.
    default_lookup = {_canonical_detector_name(k): float(v) for k, v in DEFAULT_DETECTOR_ANGLES_DEG.items()}
    missing = [det for det in detectors if _canonical_detector_name(det) not in default_lookup]
    if missing:
        raise ValueError(
            "Detector position [deg] is required because no default angle exists for detector column(s): "
            f"{', '.join(missing)}."
        )
    return {det: default_lookup[_canonical_detector_name(det)] for det in detectors}


def _design_matrix(alpha_deg: np.ndarray) -> np.ndarray:
    """
    Build the design matrix for:
        n(alpha) = a + p cos(4 alpha) + q sin(4 alpha)
    """
    x = np.deg2rad(4.0 * alpha_deg)
    return np.column_stack([np.ones_like(alpha_deg), np.cos(x), np.sin(x)])


def _fit_model(alpha_deg: np.ndarray, a: float, b: float, phi_rad: float) -> np.ndarray:
    """
    Evaluate:
        n(alpha) = a + b cos(4 alpha + 2 phi)
    """
    x = np.deg2rad(4.0 * alpha_deg)
    return a + b * np.cos(x + 2.0 * phi_rad)


def _fit_one_channel(alpha_deg: np.ndarray, norm_counts: np.ndarray, detector_angle_deg: float) -> dict[str, Any]:
    """
    Fit one detector channel with:
        n(alpha) = a + b cos(4 alpha + 2 phi)

    The fit is performed linearly as:
        n(alpha) = a + p cos(4 alpha) + q sin(4 alpha)

    with the conversion:
        p = b cos(2 phi)
        q = -b sin(2 phi)
        2 phi = atan2(-q, p)
        delta = phi - detector_angle
    """
    norm_counts = np.asarray(norm_counts, dtype=float)
    beta, *_ = np.linalg.lstsq(_design_matrix(alpha_deg), norm_counts, rcond=None)
    a, p, q = [float(v) for v in beta]

    b = float(np.sqrt(p * p + q * q))
    two_phi_rad = float(np.arctan2(-q, p))
    phi_rad = 0.5 * two_phi_rad
    phi_deg = float(np.rad2deg(phi_rad))

    detector_angle_rad = float(np.deg2rad(detector_angle_deg))
    delta_rad = float(phi_rad - detector_angle_rad)
    delta_deg = float(np.rad2deg(delta_rad))

    fitted_at_data = _fit_model(alpha_deg, a, b, phi_rad)
    modulation_depth = float(b / a) if abs(a) > 0 else float("nan")

    return {
        "a": a,
        "b": b,
        "phi_rad": phi_rad,
        "phi_deg": phi_deg,
        "two_phi_deg": 2.0 * phi_deg,
        "detector_angle_deg": float(detector_angle_deg),
        "delta_rad": delta_rad,
        "delta_deg": delta_deg,
        "two_delta_deg": 2.0 * delta_deg,
        "p_cos4": p,
        "q_sin4": q,
        "modulation_depth": modulation_depth,
        "norm_counts": norm_counts,
        "fitted_at_data": fitted_at_data,
        "residuals": norm_counts - fitted_at_data,
    }


def _calculate_mu(alpha_deg: np.ndarray, fit_result: dict[str, Any], alpha_ref_deg: float = 0.0) -> tuple[np.ndarray, int]:
    """
    Calculate the squared replacement for the Polar plot:
        mu_squared(alpha) = [1 ± cos(4 alpha + 2 delta)] / 2

    The sign is chosen so that mu_squared is close to 1 at alpha_ref_deg.
    The function name and returned JSON keys are kept as mu_* for frontend/API
    compatibility, but the returned values are now the squared formula values.
    """
    delta = float(fit_result["delta_rad"])

    phase = np.deg2rad(4.0 * alpha_deg) + 2.0 * delta
    cos_phase = np.cos(phase)

    phase_ref = np.deg2rad(4.0 * alpha_ref_deg) + 2.0 * delta
    cos_ref = float(np.cos(phase_ref))
    sign = 1 if cos_ref >= 0 else -1

    mu_squared = (1.0 + sign * cos_phase) / 2.0
    mu_squared = np.clip(mu_squared, 0.0, 1.0)
    return mu_squared, sign


def _calculate_mu_data_from_counts(
    alpha_deg: np.ndarray,
    norm_counts: np.ndarray,
    fit_result: dict[str, Any],
    sign: int,
    alpha_ref_deg: float = 0.0,
) -> np.ndarray:
    """
    Estimate point-by-point mu values from measured normalized counts.

    The measured normalized count for one detector is first converted to the
    fitted cosine coordinate by
        cos(4a + 2phi) = (n_meas - a) / b.
    Then the detector azimuth correction phi -> delta = phi - detector_angle
    is applied, and finally mu = [1 +/- cos(4a + 2delta)] / 2.

    For detector positions of 0, 90, 180 and 270 deg this correction is exact
    because sin(2*detector_angle) is zero.  For other detector angles, the
    measured cosine component is combined with the fitted quadrature component
    to keep the transformation stable.
    """
    alpha_deg = np.asarray(alpha_deg, dtype=float)
    norm_counts = np.asarray(norm_counts, dtype=float)

    a = float(fit_result["a"])
    b = float(fit_result["b"])
    if not math.isfinite(b) or abs(b) < 1.0e-12:
        mu_model, _ = _calculate_mu(alpha_deg, fit_result, alpha_ref_deg=alpha_ref_deg)
        return mu_model

    cos_phase_data = np.clip((norm_counts - a) / b, -1.0, 1.0)

    phi_rad = float(fit_result["phi_rad"])
    detector_angle_rad = float(fit_result["detector_angle_deg"]) * math.pi / 180.0
    detector_phase = 2.0 * detector_angle_rad
    cos_detector = math.cos(detector_phase)
    sin_detector = math.sin(detector_phase)

    if abs(sin_detector) < 1.0e-12:
        cos_delta_data = cos_phase_data * cos_detector
    else:
        phase_model = np.deg2rad(4.0 * alpha_deg) + 2.0 * phi_rad
        cos_delta_data = cos_phase_data * cos_detector + np.sin(phase_model) * sin_detector

    mu_data = (1.0 + int(sign) * cos_delta_data) / 2.0
    return np.clip(mu_data, 0.0, 1.0)


def _calculate_mu_stat_sigma_from_counts(
    norm_counts: np.ndarray,
    total_counts: np.ndarray,
    fit_result: dict[str, Any],
) -> np.ndarray:
    """
    Propagate counting statistics to point-by-point mu uncertainty for one detector.

    The normalized count is treated as a binomial/multinomial fraction,
        sigma_n ~= sqrt(n * (1 - n) / N_total).
    Since cos = (n - a) / b and mu = (1 +/- cos_corrected) / 2,
        sigma_mu ~= 0.5 * |d cos_corrected / d n| * sigma_n.

    With the current correction, d cos_corrected / d n = cos(2 theta_detector) / b.
    For the usual detector positions 0, 90, 180 and 270 deg this gives
    |d cos_corrected / d n| = 1 / |b|.
    """
    norm_counts = np.asarray(norm_counts, dtype=float)
    total_counts = np.asarray(total_counts, dtype=float)

    b = abs(float(fit_result["b"]))
    if not math.isfinite(b) or b < 1.0e-12:
        return np.zeros_like(norm_counts, dtype=float)

    detector_angle_rad = float(fit_result["detector_angle_deg"]) * math.pi / 180.0
    derivative_factor = abs(math.cos(2.0 * detector_angle_rad)) / b

    safe_total = np.maximum(total_counts, 1.0)
    variance_n = np.clip(norm_counts * (1.0 - norm_counts), 0.0, None) / safe_total
    sigma_n = np.sqrt(variance_n)
    return 0.5 * derivative_factor * sigma_n


def _fit_average_mu_points(
    alpha_deg: np.ndarray,
    mu_mean_data: np.ndarray,
    alpha_dense: np.ndarray,
    sigma_data: np.ndarray | None = None,
) -> tuple[np.ndarray, dict[str, float]]:
    """Fit averaged discrete mu points with y = a + p cos(4a) + q sin(4a).

    If sigma_data is provided, a weighted least-squares fit with weights
    1/sigma_data^2 is used.
    """
    alpha_deg = np.asarray(alpha_deg, dtype=float)
    mu_mean_data = np.asarray(mu_mean_data, dtype=float)
    alpha_dense = np.asarray(alpha_dense, dtype=float)

    if len(alpha_deg) == 0:
        return np.array([], dtype=float), {}
    if len(alpha_deg) == 1:
        value = float(mu_mean_data[0])
        return np.full_like(alpha_dense, value, dtype=float), {
            "a": value,
            "p_cos4": 0.0,
            "q_sin4": 0.0,
            "b": 0.0,
            "phase_deg": 0.0,
        }

    x = _design_matrix(alpha_deg)
    y = mu_mean_data
    if sigma_data is not None:
        sigma = np.asarray(sigma_data, dtype=float)
        valid_sigma = np.all(np.isfinite(sigma)) and sigma.shape == y.shape and np.all(sigma > 0)
    else:
        valid_sigma = False

    if valid_sigma:
        weights = 1.0 / sigma
        beta, *_ = np.linalg.lstsq(x * weights[:, None], y * weights, rcond=None)
        fit_method = "weighted least squares"
    else:
        beta, *_ = np.linalg.lstsq(x, y, rcond=None)
        fit_method = "least squares"

    a, p, q = [float(v) for v in beta]
    fitted_dense = _design_matrix(alpha_dense) @ beta
    b = float(np.sqrt(p * p + q * q))
    phase_deg = float(np.rad2deg(np.arctan2(-q, p)))
    return fitted_dense.astype(float), {
        "a": a,
        "p_cos4": p,
        "q_sin4": q,
        "b": b,
        "phase_deg": phase_deg,
        "fit_method": fit_method,
    }


def calc_polarization_from_text(
    data_text: str,
    detector_angles_deg: Any = None,
    alpha_ref_deg: float = 0.0,
) -> dict[str, Any]:
    try:
        alpha, detectors, counts_by_detector, meta = _parse_count_table(data_text)
        detector_angles = _parse_detector_angles(detectors, detector_angles_deg)
        total_counts = np.asarray(meta["total_counts"], dtype=float)

        normalized: dict[str, np.ndarray] = {
            det: counts_by_detector[det] / total_counts for det in detectors
        }

        results: dict[str, dict[str, Any]] = {}
        for det in detectors:
            results[det] = _fit_one_channel(alpha, normalized[det], detector_angles[det])

        if len(alpha) == 1:
            alpha_dense = np.array([float(alpha[0])], dtype=float)
        else:
            alpha_dense = np.linspace(float(np.min(alpha)), float(np.max(alpha)), 1000)

        fit_dense: dict[str, list[float]] = {}
        mu_dense: dict[str, list[float]] = {}
        mu_data: dict[str, list[float]] = {}
        mu_signs: dict[str, int] = {}
        fit_table: dict[str, dict[str, float]] = {}

        for det in detectors:
            res = results[det]
            fit_dense[det] = _fit_model(alpha_dense, res["a"], res["b"], res["phi_rad"]).tolist()
            mu_dense_arr, sign = _calculate_mu(alpha_dense, res, alpha_ref_deg=alpha_ref_deg)
            mu_data_arr = _calculate_mu_data_from_counts(
                alpha, normalized[det], res, sign, alpha_ref_deg=alpha_ref_deg
            )
            mu_dense[det] = mu_dense_arr.tolist()
            mu_data[det] = mu_data_arr.tolist()
            mu_signs[det] = int(sign)
            fit_table[det] = {
                "a": float(res["a"]),
                "b": float(res["b"]),
                "phi_deg": float(res["phi_deg"]),
                "2phi_deg": float(res["two_phi_deg"]),
                "detector_angle_deg": float(res["detector_angle_deg"]),
                "delta_deg = phi - angle": float(res["delta_deg"]),
                "2delta_deg": float(res["two_delta_deg"]),
                "p_cos4": float(res["p_cos4"]),
                "q_sin4": float(res["q_sin4"]),
                "b/a": float(res["modulation_depth"]),
            }

        mu_stack = np.array([mu_dense[det] for det in detectors], dtype=float)
        mu_mean_detector_fit = np.mean(mu_stack, axis=0)
        mu_std_detector_fit = np.std(mu_stack, axis=0)

        # Scheme B for the Average mu(alpha) plot:
        #   1) convert each detector's measured normalized count at each alpha
        #      into a point-by-point, detector-azimuth-corrected mu value;
        #   2) average those detector mu values at each alpha;
        #   3) use the standard error of that detector-corrected mean,
        #      s_mu / sqrt(N_det), as the data-point error bar;
        #   4) refit the averaged discrete points for the smooth line using
        #      these standard errors as weighted least-squares uncertainties.
        mu_data_stack = np.array([mu_data[det] for det in detectors], dtype=float)
        mu_mean_data = np.mean(mu_data_stack, axis=0)

        n_detectors = len(detectors)
        if n_detectors > 1:
            # Sample standard deviation of the corrected detector mu values at
            # each alpha.  This describes detector-to-detector spread after the
            # azimuth correction.
            mu_detector_spread_data = np.std(mu_data_stack, axis=0, ddof=1)
            # Standard error of the mean: uncertainty of the averaged mu point.
            mu_std_data = mu_detector_spread_data / math.sqrt(n_detectors)
        else:
            mu_detector_spread_data = np.zeros_like(mu_mean_data, dtype=float)
            mu_std_data = np.zeros_like(mu_mean_data, dtype=float)

        positive_sem = mu_std_data[np.isfinite(mu_std_data) & (mu_std_data > 0)]
        if positive_sem.size:
            sem_floor = float(np.min(positive_sem))
            mu_fit_sigma_data = np.where(mu_std_data > 0, mu_std_data, sem_floor)
        else:
            mu_fit_sigma_data = np.ones_like(mu_mean_data, dtype=float)

        # Keep the propagated count-statistics uncertainty available for
        # diagnostics, but it is no longer used as the plotted error bar.
        mu_sigma_detector_stack = np.array(
            [
                _calculate_mu_stat_sigma_from_counts(normalized[det], total_counts, results[det])
                for det in detectors
            ],
            dtype=float,
        )
        mu_count_stat_sigma_data = (
            np.sqrt(np.sum(mu_sigma_detector_stack * mu_sigma_detector_stack, axis=0)) / n_detectors
            if n_detectors > 0 else np.zeros_like(mu_mean_data, dtype=float)
        )

        # The smooth curve in the Average mu(alpha) plot is not fitted from
        # the averaged discrete data points.  Instead, it is the direct mean of
        # the already azimuth-corrected mu(alpha) curves from all detectors.
        # This keeps the line tied to the per-detector fitted mu curves, while
        # the data markers still show the point-by-point mu values estimated
        # from the measured counts and their SEM across detectors.
        mu_mean = mu_mean_detector_fit
        mu_mean_fit_table = {
            "method": "mean of detector mu curves",
            "n_detectors": float(n_detectors),
            "note": "Smooth line is the arithmetic mean of detector corrected mu(alpha) curves; data markers are count-inverted mean mu points.",
        }

        detector_angles_text = " ".join(f"{detector_angles[det]:g}" for det in detectors)

        return {
            "ok": True,
            "state": "DONE",
            "message": (
                f"Polar analysis completed. Detectors: {', '.join(detectors)}. "
                f"Detector positions [deg]: {detector_angles_text}. "
                f"Raw rows: {meta['n_raw_rows']}; combined angles: {meta['n_combined_rows']}."
            ),
            "detectors": detectors,
            "detector_angles_deg": {det: float(detector_angles[det]) for det in detectors},
            "detector_angles_text": detector_angles_text,
            "alpha": alpha.tolist(),
            "alpha_dense": alpha_dense.tolist(),
            "counts": {det: counts_by_detector[det].tolist() for det in detectors},
            "total_counts": total_counts.tolist(),
            "normalized": {det: normalized[det].tolist() for det in detectors},
            "fit_dense": fit_dense,
            "mu_dense": mu_dense,
            "mu_data": mu_data,
            "mu_mean": mu_mean.tolist(),
            "mu_std": mu_std_data.tolist(),
            "mu_mean_data": mu_mean_data.tolist(),
            "mu_std_data": mu_std_data.tolist(),
            "mu_sem_data": mu_std_data.tolist(),
            "mu_detector_spread_data": mu_detector_spread_data.tolist(),
            "mu_count_stat_sigma_data": mu_count_stat_sigma_data.tolist(),
            "mu_fit_sigma_data": mu_fit_sigma_data.tolist(),
            "mu_mean_detector_fit": mu_mean_detector_fit.tolist(),
            "mu_std_detector_fit": mu_std_detector_fit.tolist(),
            "mu_mean_fit_table": mu_mean_fit_table,
            "mu_signs": mu_signs,
            "fit_table": fit_table,
            "skipped_lines": meta["skipped_lines"],
            "repeated_angles_combined": meta["repeated_angles_combined"],
        }
    except Exception as exc:
        return {
            "ok": False,
            "state": "ERROR",
            "message": str(exc),
        }
