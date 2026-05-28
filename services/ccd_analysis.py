from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

import numpy as np


@dataclass(frozen=True)
class CCDAnalysisConfig:
    """Runtime CCD frame-analysis settings used by the backend proxy.

    All percentile-like values are stored as fractions in [0, 1].  The
    frontend may send them as either fractions or percentages; values above
    1 are interpreted as percentages for convenience.
    """

    auto_scale_enabled: bool = False
    spot_tracking_enabled: bool = False
    display_lower_percentile: float = 0.01
    display_upper_percentile: float = 0.995
    centroid_background_percentile: float = 0.10
    centroid_clip_percentile: float = 0.995
    centroid_threshold_fraction: float = 0.20
    centroid_radius_factor: float = 2.0
    centroid_min_radius_px: float = 3.0
    tracking_roi_enabled: bool = False
    tracking_roi_center_x: float | None = None
    tracking_roi_center_y: float | None = None
    tracking_roi_radius_px: float | None = None

    def to_metadata(self) -> dict[str, Any]:
        return asdict(self)


def _finite_float(value: Any, fallback: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return fallback
    return parsed if np.isfinite(parsed) else fallback


def _finite_float_or_none(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if np.isfinite(parsed) else None


def _bool_from_payload(value: Any, fallback: bool) -> bool:
    if value is None:
        return fallback
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and np.isfinite(value):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "enabled"}:
        return True
    if text in {"0", "false", "no", "off", "disabled"}:
        return False
    return fallback


def _fraction_from_payload(value: Any, fallback: float, min_value: float, max_value: float) -> float:
    parsed = _finite_float_or_none(value)
    if parsed is None:
        return fallback
    # Accept either 0.995 or 99.5 from callers. Keep the original floating-point
    # precision; invalid values fall back to the previous backend setting instead
    # of being silently clipped to 0 or 100.
    if parsed > 1.0 and max_value <= 1.0:
        parsed /= 100.0
    if parsed < min_value or parsed > max_value:
        return fallback
    return float(parsed)


def _ordered_fraction_pair(
    lower: float,
    upper: float,
    *,
    fallback_lower: float,
    fallback_upper: float,
) -> tuple[float, float]:
    # The UI requires strict ordering, but the backend also protects against
    # malformed direct API calls.  Do not auto-adjust the pair, because that can
    # turn a precise user value such as 99.99 into another value.
    if lower < upper:
        return float(lower), float(upper)
    return float(fallback_lower), float(fallback_upper)


def update_analysis_config(config: CCDAnalysisConfig, payload: dict[str, Any] | None) -> CCDAnalysisConfig:
    """Return a validated config updated from a frontend payload."""
    if not isinstance(payload, dict):
        return config

    auto_scale_enabled = _bool_from_payload(
        payload.get("auto_scale_enabled", payload.get("display_auto_scale_enabled")),
        config.auto_scale_enabled,
    )
    spot_tracking_enabled = _bool_from_payload(
        payload.get("spot_tracking_enabled", payload.get("centroid_enabled")),
        config.spot_tracking_enabled,
    )

    lower = _fraction_from_payload(
        payload.get("display_lower_percentile", payload.get("auto_lower_percentile")),
        config.display_lower_percentile,
        0.0,
        1.0,
    )
    upper = _fraction_from_payload(
        payload.get("display_upper_percentile", payload.get("auto_upper_percentile")),
        config.display_upper_percentile,
        0.0,
        1.0,
    )
    lower, upper = _ordered_fraction_pair(
        lower,
        upper,
        fallback_lower=config.display_lower_percentile,
        fallback_upper=config.display_upper_percentile,
    )

    background = _fraction_from_payload(
        payload.get("centroid_background_percentile"),
        config.centroid_background_percentile,
        0.0,
        1.0,
    )
    clip = _fraction_from_payload(
        payload.get("centroid_clip_percentile"),
        config.centroid_clip_percentile,
        0.0,
        1.0,
    )
    background, clip = _ordered_fraction_pair(
        background,
        clip,
        fallback_lower=config.centroid_background_percentile,
        fallback_upper=config.centroid_clip_percentile,
    )

    threshold = _fraction_from_payload(
        payload.get("centroid_threshold_fraction"),
        config.centroid_threshold_fraction,
        0.0,
        1.0,
    )
    radius_factor = _finite_float(payload.get("centroid_radius_factor"), config.centroid_radius_factor)
    radius_factor = float(np.clip(radius_factor, 0.1, 20.0))
    min_radius = _finite_float(payload.get("centroid_min_radius_px"), config.centroid_min_radius_px)
    min_radius = float(np.clip(min_radius, 1.0, 1000.0))

    tracking_roi_enabled = _bool_from_payload(
        payload.get("tracking_roi_enabled", payload.get("centroid_roi_enabled")),
        config.tracking_roi_enabled,
    )
    roi_center_x = _finite_float_or_none(
        payload.get("tracking_roi_center_x", payload.get("centroid_roi_center_x"))
    )
    if roi_center_x is None:
        roi_center_x = config.tracking_roi_center_x
    roi_center_y = _finite_float_or_none(
        payload.get("tracking_roi_center_y", payload.get("centroid_roi_center_y"))
    )
    if roi_center_y is None:
        roi_center_y = config.tracking_roi_center_y
    roi_radius = _finite_float_or_none(
        payload.get("tracking_roi_radius_px", payload.get("centroid_roi_radius"))
    )
    if roi_radius is None:
        roi_radius = config.tracking_roi_radius_px
    if roi_radius is not None:
        roi_radius = float(np.clip(roi_radius, 1.0, 1_000_000.0))

    return replace(
        config,
        auto_scale_enabled=auto_scale_enabled,
        spot_tracking_enabled=spot_tracking_enabled,
        display_lower_percentile=lower,
        display_upper_percentile=upper,
        centroid_background_percentile=background,
        centroid_clip_percentile=clip,
        centroid_threshold_fraction=threshold,
        centroid_radius_factor=radius_factor,
        centroid_min_radius_px=min_radius,
        tracking_roi_enabled=tracking_roi_enabled,
        tracking_roi_center_x=roi_center_x,
        tracking_roi_center_y=roi_center_y,
        tracking_roi_radius_px=roi_radius,
    )


def _frame_array_from_bytes(frame_bytes: bytes, meta: dict[str, Any]) -> tuple[np.ndarray | None, str | None]:
    dtype_name = str(meta.get("dtype") or "uint16").lower()
    width = int(meta.get("width") or 0)
    height = int(meta.get("height") or 0)
    if width <= 0 or height <= 0:
        return None, "Frame metadata has invalid width/height."

    if dtype_name == "uint16":
        byte_order = str(meta.get("byte_order") or "little_endian").lower()
        dtype = np.dtype(">u2") if byte_order in {"big", "big_endian", "be"} else np.dtype("<u2")
        bytes_per_pixel = 2
    elif dtype_name == "uint8":
        dtype = np.dtype("u1")
        bytes_per_pixel = 1
    else:
        return None, f"Backend CCD analysis supports uint16/uint8 frames, not {dtype_name}."

    expected_bytes = width * height * bytes_per_pixel
    if len(frame_bytes) < expected_bytes:
        return None, f"Frame byte count is {len(frame_bytes)}, expected at least {expected_bytes}."

    arr = np.frombuffer(frame_bytes[:expected_bytes], dtype=dtype, count=width * height)
    if not arr.dtype.isnative:
        arr = arr.astype(np.uint16 if dtype_name == "uint16" else np.uint8, copy=True)
    arr = arr.reshape((height, width))
    return arr, None


def _histogram_for_frame(frame: np.ndarray) -> np.ndarray:
    if frame.dtype == np.uint8:
        return np.bincount(frame.ravel(), minlength=256)
    return np.bincount(frame.ravel(), minlength=65536)


def _hist_percentile(cdf: np.ndarray, percentile: float, total_count: int) -> int:
    if total_count <= 0:
        return 0
    p = float(np.clip(percentile, 0.0, 1.0))
    # Equivalent to sorted_values[floor(p * (N - 1))], using 1-based CDF count.
    target = int(np.floor(p * max(0, total_count - 1))) + 1
    return int(np.searchsorted(cdf, target, side="left"))


# Use sparse first-pass centroid moments only when the thresholded signal is
# genuinely sparse.  Otherwise dense NumPy reductions are usually faster than
# allocating boolean/index arrays for many selected pixels.
_CENTROID_SPARSE_FRACTION_LIMIT = 0.05


def _weighted_sum(a: np.ndarray, b: np.ndarray) -> float:
    """Return sum(a * b) using a fast 1-D reduction path.

    np.dot can be unexpectedly slow for the selected-pixel vectors produced by
    the sparse centroid path on some NumPy/BLAS builds.  einsum keeps the same
    weighted-moment math but avoids that slow BLAS dispatch path and does not
    allocate the temporary array that ``np.sum(a * b)`` would create.
    """
    return float(np.einsum("i,i->", a, b, optimize=False))


def _weighted_square_sum(weights: np.ndarray, delta: np.ndarray) -> float:
    """Return sum(weights * delta**2) without materializing delta**2."""
    return float(np.einsum("i,i,i->", weights, delta, delta, optimize=False))


def _hist_count_greater_than(cdf: np.ndarray, value: float, total_count: int) -> int:
    """Return number of integer-valued pixels strictly greater than ``value``.

    The input frames are uint8/uint16, so a CDF can answer count_nonzero-style
    queries without another full-frame scan.  For example, count(frame > 100.3)
    is the count of pixels in bins 101 and above, i.e. total - cdf[100].
    """
    if total_count <= 0:
        return 0
    if not np.isfinite(value):
        return 0
    bin_index = int(np.floor(float(value)))
    if bin_index < 0:
        return int(total_count)
    if bin_index >= cdf.size - 1:
        return 0
    return int(total_count - int(cdf[bin_index]))


def _tracking_roi_geometry(frame: np.ndarray, config: CCDAnalysisConfig) -> dict[str, Any] | None:
    """Return clipped circular ROI geometry in source pixel coordinates."""
    if not config.tracking_roi_enabled:
        return None

    height, width = frame.shape
    if width <= 0 or height <= 0:
        return None

    default_x = (width - 1) / 2.0
    default_y = (height - 1) / 2.0
    default_radius = float(np.sqrt(width * width + height * height) / 2.0)
    center_x = config.tracking_roi_center_x if config.tracking_roi_center_x is not None else default_x
    center_y = config.tracking_roi_center_y if config.tracking_roi_center_y is not None else default_y
    radius = config.tracking_roi_radius_px if config.tracking_roi_radius_px is not None else default_radius

    center_x = float(np.clip(_finite_float(center_x, default_x), 0.0, max(0.0, width - 1.0)))
    center_y = float(np.clip(_finite_float(center_y, default_y), 0.0, max(0.0, height - 1.0)))
    radius = float(np.clip(_finite_float(radius, default_radius), 1.0, max(1.0, np.sqrt(width * width + height * height))))

    x_min = max(0, int(np.floor(center_x - radius)))
    x_max = min(width - 1, int(np.ceil(center_x + radius)))
    y_min = max(0, int(np.floor(center_y - radius)))
    y_max = min(height - 1, int(np.ceil(center_y + radius)))
    if x_max < x_min or y_max < y_min:
        return None

    yy, xx = np.ogrid[y_min : y_max + 1, x_min : x_max + 1]
    mask = (xx - center_x) ** 2 + (yy - center_y) ** 2 <= radius * radius
    pixel_count = int(np.count_nonzero(mask))
    if pixel_count <= 0:
        return None

    return {
        "center_x": center_x,
        "center_y": center_y,
        "radius": radius,
        "x_min": x_min,
        "x_max": x_max,
        "y_min": y_min,
        "y_max": y_max,
        "mask": mask,
        "pixel_count": pixel_count,
    }


def _histogram_for_values(values: np.ndarray, template_hist: np.ndarray) -> np.ndarray:
    minlength = int(template_hist.size) if template_hist is not None and template_hist.size else 65536
    return np.bincount(values.ravel(), minlength=minlength)


def _centroid_weighted_analysis(
    frame: np.ndarray,
    cdf: np.ndarray,
    config: CCDAnalysisConfig,
) -> dict[str, Any]:
    height, width = frame.shape
    full_total_count = frame.size
    tracking_roi = _tracking_roi_geometry(frame, config)

    cdf_for_centroid = cdf
    total_count = full_total_count
    roi_frame = None
    roi_mask = None
    if tracking_roi is not None:
        roi_frame = frame[
            tracking_roi["y_min"] : tracking_roi["y_max"] + 1,
            tracking_roi["x_min"] : tracking_roi["x_max"] + 1,
        ]
        roi_mask = tracking_roi["mask"]
        roi_values = roi_frame[roi_mask]
        total_count = int(roi_values.size)
        if total_count > 0:
            cdf_for_centroid = np.cumsum(_histogram_for_values(roi_values, cdf))

    result: dict[str, Any] = {
        "clipped_pixels": 0,
        "selected_pixels": 0,
        "spot_center_x": None,
        "spot_center_y": None,
        "rms_radius": None,
        "centroid_roi_radius_px": None,
        "centroid_selected_pixels_in_roi": 0,
        "tracking_roi_enabled": bool(config.tracking_roi_enabled),
        "tracking_roi_active": tracking_roi is not None,
        "tracking_roi_center_x": tracking_roi.get("center_x") if tracking_roi else None,
        "tracking_roi_center_y": tracking_roi.get("center_y") if tracking_roi else None,
        "tracking_roi_radius_px": tracking_roi.get("radius") if tracking_roi else None,
        "tracking_roi_pixel_count": int(total_count) if tracking_roi else int(full_total_count),
    }

    if total_count <= 0:
        return result

    background = _hist_percentile(cdf_for_centroid, config.centroid_background_percentile, total_count)
    clip_value = _hist_percentile(cdf_for_centroid, config.centroid_clip_percentile, total_count)
    if clip_value <= background:
        clip_value = background + 1

    dynamic_range = max(1.0, float(clip_value - background))
    threshold = float(config.centroid_threshold_fraction * dynamic_range)
    threshold_abs = float(background) + threshold

    # These are count_nonzero-style diagnostics.  When a user tracking ROI is
    # enabled, they are scoped to that circular ROI; otherwise they remain full-frame.
    clipped_pixels = _hist_count_greater_than(cdf_for_centroid, float(clip_value), total_count)
    if threshold_abs >= float(clip_value):
        selected_pixels = 0
    else:
        selected_pixels = _hist_count_greater_than(cdf_for_centroid, threshold_abs, total_count)
    selected_fraction = float(selected_pixels / total_count) if total_count > 0 else 0.0

    result.update(
        {
            "clipped_pixels": clipped_pixels,
            "selected_pixels": selected_pixels,
            "centroid_histogram_scope": "tracking_roi" if tracking_roi else "full_frame",
            "centroid_background_value": int(background),
            "centroid_clip_value": int(clip_value),
        }
    )
    if selected_pixels <= 0:
        return result

    use_sparse_first_pass = selected_fraction <= _CENTROID_SPARSE_FRACTION_LIMIT

    if use_sparse_first_pass:
        # Sparse path: scan once to build the boolean selection, but only form
        # weight/coordinate arrays for selected pixels.  If a user ROI is enabled,
        # intersect the threshold selection with that circular ROI.
        if tracking_roi is not None and roi_frame is not None and roi_mask is not None:
            mask = (roi_frame > threshold_abs) & roi_mask
            y_local, x_local = np.nonzero(mask)
            if x_local.size <= 0:
                return result
            x_idx = x_local + int(tracking_roi["x_min"])
            y_idx = y_local + int(tracking_roi["y_min"])
            weights = roi_frame[mask].astype(np.float32, copy=True)
        else:
            mask = frame > threshold_abs
            y_idx, x_idx = np.nonzero(mask)
            if x_idx.size <= 0:
                return result
            weights = frame[mask].astype(np.float32, copy=True)

        np.minimum(weights, float(clip_value), out=weights)
        weights -= float(background)
        weights -= threshold
        np.maximum(weights, 0.0, out=weights)

        sum_w = float(weights.sum(dtype=np.float64))
        if not (sum_w > 0.0):
            return result

        x_idx_f = x_idx.astype(np.float64, copy=False)
        y_idx_f = y_idx.astype(np.float64, copy=False)
        x0 = _weighted_sum(weights, x_idx_f) / sum_w
        y0 = _weighted_sum(weights, y_idx_f) / sum_w
        dx = x_idx_f - x0
        dy = y_idx_f - y0
        sum_r2 = _weighted_square_sum(weights, dx) + _weighted_square_sum(weights, dy)
    else:
        # Dense path: use axis reductions.  With a user ROI, work only on the
        # bounding rectangle and zero pixels outside the circular ROI.
        if tracking_roi is not None and roi_frame is not None and roi_mask is not None:
            work = roi_frame.astype(np.float32, copy=True)
            np.minimum(work, float(clip_value), out=work)
            work -= float(background)
            work -= threshold
            np.maximum(work, 0.0, out=work)
            work *= roi_mask
            x_axis = np.arange(tracking_roi["x_min"], tracking_roi["x_max"] + 1, dtype=np.float64)
            y_axis = np.arange(tracking_roi["y_min"], tracking_roi["y_max"] + 1, dtype=np.float64)
        else:
            work = frame.astype(np.float32, copy=True)
            np.minimum(work, float(clip_value), out=work)
            work -= float(background)
            work -= threshold
            np.maximum(work, 0.0, out=work)
            x_axis = np.arange(width, dtype=np.float64)
            y_axis = np.arange(height, dtype=np.float64)

        sum_w = float(work.sum(dtype=np.float64))
        if not (sum_w > 0.0):
            return result

        col_w = work.sum(axis=0, dtype=np.float64)
        row_w = work.sum(axis=1, dtype=np.float64)
        x0 = _weighted_sum(col_w, x_axis) / sum_w
        y0 = _weighted_sum(row_w, y_axis) / sum_w
        dx = x_axis - x0
        dy = y_axis - y0
        sum_r2 = _weighted_square_sum(col_w, dx) + _weighted_square_sum(row_w, dy)

    rms_radius = float(np.sqrt(max(0.0, sum_r2 / sum_w)))
    radius = float(max(config.centroid_min_radius_px, config.centroid_radius_factor * rms_radius))

    x_min = max(0, int(np.floor(x0 - radius)))
    x_max = min(width - 1, int(np.ceil(x0 + radius)))
    y_min = max(0, int(np.floor(y0 - radius)))
    y_max = min(height - 1, int(np.ceil(y0 + radius)))

    final_x = x0
    final_y = y0
    final_w = sum_w
    selected_roi = 0
    if x_max >= x_min and y_max >= y_min:
        sub = frame[y_min : y_max + 1, x_min : x_max + 1].astype(np.float32, copy=True)
        np.minimum(sub, float(clip_value), out=sub)
        sub -= float(background)
        sub -= threshold
        np.maximum(sub, 0.0, out=sub)

        yy, xx = np.ogrid[y_min : y_max + 1, x_min : x_max + 1]
        final_mask = (xx - x0) ** 2 + (yy - y0) ** 2 <= radius * radius
        if tracking_roi is not None:
            final_mask &= (
                (xx - float(tracking_roi["center_x"])) ** 2
                + (yy - float(tracking_roi["center_y"])) ** 2
                <= float(tracking_roi["radius"]) ** 2
            )
        sub *= final_mask
        sum_w2 = float(sub.sum(dtype=np.float64))
        selected_roi = int(np.count_nonzero(sub > 0.0))
        if sum_w2 > 0.0:
            sub_col_w = sub.sum(axis=0, dtype=np.float64)
            sub_row_w = sub.sum(axis=1, dtype=np.float64)
            final_x = _weighted_sum(sub_col_w, np.arange(x_min, x_max + 1, dtype=np.float64)) / sum_w2
            final_y = _weighted_sum(sub_row_w, np.arange(y_min, y_max + 1, dtype=np.float64)) / sum_w2
            final_w = sum_w2

    result.update(
        {
            "spot_center_x": final_x,
            "spot_center_y": final_y,
            "spot_first_pass_x": x0,
            "spot_first_pass_y": y0,
            "rms_radius": rms_radius,
            "centroid_roi_radius_px": radius,
            "centroid_selected_pixels_in_roi": selected_roi,
            "centroid_total_weight": sum_w,
            "centroid_final_weight": final_w,
        }
    )
    return result


def analyze_ccd_frame(frame_bytes: bytes, meta: dict[str, Any], config: CCDAnalysisConfig) -> dict[str, Any]:
    """Return metadata augmented with optional backend CCD analysis.

    The binary frame is never modified.  Expensive frame analysis is gated by
    the frontend state:

    * Auto scale enabled -> build a full-frame histogram and compute vmin/vmax.
    * Spot tracking enabled -> compute the robust centroid and RMS radius.
    * Both disabled -> skip frame parsing/histogramming and only forward metadata.
    """
    analyzed = dict(meta)
    analyzed["analysis_config"] = config.to_metadata()
    analyzed["backend_auto_scale_enabled"] = bool(config.auto_scale_enabled)
    analyzed["backend_spot_tracking_enabled"] = bool(config.spot_tracking_enabled)
    analyzed["analyze_enabled"] = bool(config.auto_scale_enabled or config.spot_tracking_enabled)

    needs_auto_scale = bool(config.auto_scale_enabled)
    needs_spot_tracking = bool(config.spot_tracking_enabled)
    if not needs_auto_scale and not needs_spot_tracking:
        analyzed["analysis_skipped"] = "auto_scale_and_spot_tracking_disabled"
        return analyzed

    frame, warning = _frame_array_from_bytes(frame_bytes, analyzed)
    if frame is None:
        if warning:
            analyzed["analysis_warning"] = warning
            analyzed["warning"] = warning if not analyzed.get("warning") else f"{analyzed['warning']} {warning}"
        return analyzed

    try:
        total = int(frame.size)
        hist = _histogram_for_frame(frame)
        cdf = np.cumsum(hist)
        nonzero_bins = np.flatnonzero(hist)
        frame_min = int(nonzero_bins[0]) if nonzero_bins.size else 0
        frame_max = int(nonzero_bins[-1]) if nonzero_bins.size else 0

        method_parts: list[str] = ["backend"]
        analysis: dict[str, Any] = {
            "auto_scale_enabled": needs_auto_scale,
            "spot_tracking_enabled": needs_spot_tracking,
            "histogram_bins": int(hist.size),
            "min": frame_min,
            "max": frame_max,
        }

        if needs_auto_scale:
            display_vmin = _hist_percentile(cdf, config.display_lower_percentile, total)
            display_vmax = _hist_percentile(cdf, config.display_upper_percentile, total)
            if display_vmax <= display_vmin:
                display_vmax = display_vmin + 1
            analysis.update(
                {
                    "display_vmin": int(display_vmin),
                    "display_vmax": int(display_vmax),
                    "vmin_auto": int(display_vmin),
                    "vmax_auto": int(display_vmax),
                    "display_lower_percentile": config.display_lower_percentile,
                    "display_upper_percentile": config.display_upper_percentile,
                }
            )
            method_parts.append("display_histogram")

        if needs_spot_tracking:
            analysis.update(_centroid_weighted_analysis(frame, cdf, config))
            analysis["center_x"] = analysis.get("spot_center_x")
            analysis["center_y"] = analysis.get("spot_center_y")
            method_parts.append("vectorized_moments")

        analysis["method"] = "_".join(method_parts)
        top_level_update: dict[str, Any] = {
            "analysis": analysis,
            "analysis_method": analysis["method"],
            "min": frame_min,
            "max": frame_max,
        }
        if needs_auto_scale:
            top_level_update["display_vmin"] = analysis["display_vmin"]
            top_level_update["display_vmax"] = analysis["display_vmax"]
            top_level_update["vmin_auto"] = analysis["display_vmin"]
            top_level_update["vmax_auto"] = analysis["display_vmax"]
        if needs_spot_tracking:
            top_level_update.update(
                {
                    "spot_center_x": analysis.get("spot_center_x"),
                    "spot_center_y": analysis.get("spot_center_y"),
                    "center_x": analysis.get("spot_center_x"),
                    "center_y": analysis.get("spot_center_y"),
                    "rms_radius": analysis.get("rms_radius"),
                    "centroid_roi_radius_px": analysis.get("centroid_roi_radius_px"),
                    "tracking_roi_enabled": analysis.get("tracking_roi_enabled"),
                    "tracking_roi_active": analysis.get("tracking_roi_active"),
                    "tracking_roi_center_x": analysis.get("tracking_roi_center_x"),
                    "tracking_roi_center_y": analysis.get("tracking_roi_center_y"),
                    "tracking_roi_radius_px": analysis.get("tracking_roi_radius_px"),
                }
            )
        else:
            top_level_update.update(
                {
                    "spot_center_x": None,
                    "spot_center_y": None,
                    "center_x": None,
                    "center_y": None,
                    "rms_radius": None,
                    "centroid_roi_radius_px": None,
                    "tracking_roi_enabled": bool(config.tracking_roi_enabled),
                    "tracking_roi_active": False,
                    "tracking_roi_center_x": None,
                    "tracking_roi_center_y": None,
                    "tracking_roi_radius_px": None,
                }
            )

        analyzed.update(top_level_update)
    except Exception as exc:  # Keep frame streaming alive if analysis fails.
        analyzed["analysis_warning"] = f"Backend CCD analysis failed: {exc}"
        analyzed["warning"] = analyzed["analysis_warning"] if not analyzed.get("warning") else f"{analyzed['warning']} {analyzed['analysis_warning']}"
    return analyzed
