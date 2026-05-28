from __future__ import annotations

import numpy as np

MAX_BINS = 16384
# Auto-scale ignores the lowest calibrated channel and a small neighborhood above it.
# This prevents low-end electronic noise/pedestal counts from forcing the plot
# minimum to the noisy first channels. The value is in original ADC channels;
# it is converted to calibrated units through event_width.
AUTOSCALE_LOW_END_SKIP_CHANNELS = 64


def _interval_cover_fraction(
    interval_start: np.ndarray,
    interval_end: np.ndarray,
    *,
    tmin_rel: float | None = None,
    tmax_rel: float | None = None,
    exclude_ranges: list[tuple[float, float]] | None = None,
) -> np.ndarray:
    """Return the selected fraction of each time interval.

    This is mainly used for compact N42 spectra.  A channel increment acquired
    over [t0, t1] contributes only by the fraction of that interval covered by
    the selected Time Window after subtracting excluded breakdown windows.
    """
    t0 = np.asarray(interval_start, dtype=float)
    t1 = np.asarray(interval_end, dtype=float)
    if t0.shape != t1.shape:
        return np.zeros(0, dtype=float)

    finite = np.isfinite(t0) & np.isfinite(t1)
    start = np.minimum(t0, t1)
    end = np.maximum(t0, t1)
    duration = end - start
    frac = np.zeros_like(start, dtype=float)

    point = finite & (duration <= 0.0)
    if np.any(point):
        tp = end[point]
        keep = np.ones(tp.shape, dtype=bool)
        if tmin_rel is not None:
            keep &= tp >= float(tmin_rel)
        if tmax_rel is not None:
            keep &= tp <= float(tmax_rel)
        if exclude_ranges:
            for ex0, ex1 in exclude_ranges:
                a, b = sorted((float(ex0), float(ex1)))
                keep &= ~((tp >= a) & (tp <= b))
        frac[point] = keep.astype(float)

    span = finite & (duration > 0.0)
    if np.any(span):
        sel_left = start[span].copy()
        sel_right = end[span].copy()
        if tmin_rel is not None:
            sel_left = np.maximum(sel_left, float(tmin_rel))
        if tmax_rel is not None:
            sel_right = np.minimum(sel_right, float(tmax_rel))
        selected = np.maximum(0.0, sel_right - sel_left)
        if exclude_ranges:
            for ex0, ex1 in exclude_ranges:
                a, b = sorted((float(ex0), float(ex1)))
                ov = np.maximum(0.0, np.minimum(sel_right, b) - np.maximum(sel_left, a))
                selected = np.maximum(0.0, selected - ov)
        frac[span] = selected / duration[span]

    return np.clip(frac, 0.0, 1.0)


def _soft_hist_tophat_fast(
    E_sel: np.ndarray,
    edges: np.ndarray,
    event_width: np.ndarray,
    sample_weight: np.ndarray | None = None,
):
    E_sel = np.asarray(E_sel, dtype=float)
    edges = np.asarray(edges, dtype=float)
    w = np.asarray(event_width, dtype=float)
    n_bins = edges.size - 1
    if n_bins <= 0 or E_sel.size == 0:
        return None, None
    bw = edges[1] - edges[0]
    if bw <= 0:
        return None, None
    if sample_weight is None:
        weight = np.ones(E_sel.shape, dtype=float)
    else:
        weight = np.asarray(sample_weight, dtype=float)
        if weight.shape != E_sel.shape:
            return None, None
    half = 0.5 * w
    left = E_sel - half
    right = E_sel + half
    global_left = edges[0]
    global_right = edges[-1]
    m = (
        (w > 0)
        & np.isfinite(left)
        & np.isfinite(right)
        & np.isfinite(weight)
        & (weight > 0.0)
        & (right > global_left)
        & (left < global_right)
    )
    if not np.any(m):
        return None, None
    left = np.clip(left[m], global_left, global_right)
    right = np.clip(right[m], global_left, global_right)
    w = w[m]
    weight = weight[m]
    inv_w = 1.0 / w
    i0 = np.searchsorted(edges, left, side="right") - 1
    i1 = np.searchsorted(edges, right, side="left") - 1
    i0 = np.clip(i0, 0, n_bins - 1)
    i1 = np.clip(i1, 0, n_bins - 1)
    S = np.zeros(n_bins, dtype=float)
    same = i0 == i1
    if np.any(same):
        np.add.at(S, i0[same], weight[same] * (right[same] - left[same]) * inv_w[same])
    diff = ~same
    if np.any(diff):
        i0d, i1d = i0[diff], i1[diff]
        ld, rd, invd = left[diff], right[diff], inv_w[diff]
        wd = weight[diff]
        np.add.at(S, i0d, wd * (edges[i0d + 1] - ld) * invd)
        np.add.at(S, i1d, wd * (rd - edges[i1d]) * invd)
        mid_mask = i1d > i0d + 1
        if np.any(mid_mask):
            a = i0d[mid_mask] + 1
            b = i1d[mid_mask]
            val = wd[mid_mask] * bw * invd[mid_mask]
            D = np.zeros(n_bins + 1, dtype=float)
            np.add.at(D, a, val)
            np.add.at(D, b, -val)
            S += np.cumsum(D)[:-1]
    return S, 0.5 * (edges[:-1] + edges[1:])



def _empty_hist(cut_min: float, cut_max: float, bin_width: float):
    """Return a zero spectrum for a valid energy axis."""
    try:
        cut_min = float(cut_min)
        cut_max = float(cut_max)
        bin_width = float(bin_width)
    except Exception:
        return None, None
    if not (np.isfinite(cut_min) and np.isfinite(cut_max) and np.isfinite(bin_width)):
        return None, None
    if cut_max <= cut_min or bin_width <= 0:
        return None, None
    n_bins = int(np.ceil((cut_max - cut_min) / bin_width))
    n_bins = max(1, min(MAX_BINS, n_bins))
    edges = np.linspace(cut_min, cut_max, n_bins + 1)
    return np.zeros(n_bins, dtype=float), 0.5 * (edges[:-1] + edges[1:])


def _make_hist(
    E_all,
    cut_min,
    cut_max,
    bin_width,
    event_width,
    time_stamp=None,
    tmin_rel=None,
    tmax_rel=None,
    exclude_ranges=None,
    sample_weight=None,
    interval_start=None,
    interval_end=None,
):
    E_all = np.asarray(E_all, dtype=float)
    event_width = np.asarray(event_width, dtype=float)
    if E_all.size == 0 or event_width.shape != E_all.shape:
        return None, None

    if sample_weight is None:
        weight = np.ones(E_all.shape, dtype=float)
    else:
        weight = np.asarray(sample_weight, dtype=float)
        if weight.shape != E_all.shape:
            return None, None

    mask = np.isfinite(E_all) & np.isfinite(event_width) & (event_width > 0.0) & np.isfinite(weight) & (weight > 0.0)

    if interval_start is not None and interval_end is not None:
        t0 = np.asarray(interval_start, dtype=float)
        t1 = np.asarray(interval_end, dtype=float)
        if t0.shape == E_all.shape and t1.shape == E_all.shape:
            frac = _interval_cover_fraction(
                t0,
                t1,
                tmin_rel=tmin_rel,
                tmax_rel=tmax_rel,
                exclude_ranges=exclude_ranges,
            )
            if frac.shape == E_all.shape:
                weight = weight * frac
                mask &= np.isfinite(weight) & (weight > 0.0)
    elif (time_stamp is not None) and (tmin_rel is not None) and (tmax_rel is not None):
        time_stamp = np.asarray(time_stamp, dtype=float)
        if time_stamp.shape == E_all.shape:
            mask &= np.isfinite(time_stamp) & (time_stamp >= tmin_rel) & (time_stamp <= tmax_rel)

            if exclude_ranges:
                for t0, t1 in exclude_ranges:
                    mask &= ~((time_stamp >= t0) & (time_stamp <= t1))

    if not np.any(mask):
        return None, None

    E_valid = E_all[mask]
    W_valid = event_width[mask]
    Weight_valid = weight[mask]
    if cut_max <= cut_min:
        cut_min = float(np.nanmin(E_valid))
        cut_max = float(np.nanmax(E_valid))
    # Keep any top-hat channel/event whose calibrated footprint overlaps the
    # requested plotting range.  Filtering by center alone would lose partial
    # counts at the left/right boundaries.
    half_width = 0.5 * W_valid
    mask_E = ((E_valid + half_width) > cut_min) & ((E_valid - half_width) < cut_max)
    if not np.any(mask_E):
        return None, None

    bin_width = float(bin_width or 0.0)
    if bin_width <= 0:
        return None, None
    n_bins = int(np.ceil((cut_max - cut_min) / bin_width))
    n_bins = max(1, min(MAX_BINS, n_bins))
    edges = np.linspace(cut_min, cut_max, n_bins + 1)
    return _soft_hist_tophat_fast(E_valid[mask_E], edges, W_valid[mask_E], Weight_valid[mask_E])


def _estimate_channel_width(e_sel: np.ndarray, w_sel: np.ndarray | None = None) -> float | None:
    """Estimate one calibrated channel width for low-end autoscale skipping."""
    if w_sel is not None:
        w = np.asarray(w_sel, dtype=float)
        w = w[np.isfinite(w) & (w > 0.0)]
        if w.size:
            width = float(np.nanmedian(w))
            if np.isfinite(width) and width > 0.0:
                return width

    # Fallback for inputs without event_width: use the median positive spacing
    # between unique finite event values.
    e = np.asarray(e_sel, dtype=float)
    e = np.unique(e[np.isfinite(e)])
    if e.size < 2:
        return None
    diff = np.diff(np.sort(e))
    diff = diff[np.isfinite(diff) & (diff > 0.0)]
    if diff.size == 0:
        return None
    width = float(np.nanmedian(diff))
    return width if np.isfinite(width) and width > 0.0 else None


def _skip_low_end_autoscale_noise(
    e_sel: np.ndarray,
    w_sel: np.ndarray | None = None,
    skip_channels: int = AUTOSCALE_LOW_END_SKIP_CHANNELS,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Drop the lowest channel neighborhood before estimating autoscale limits."""
    e_sel = np.asarray(e_sel, dtype=float)
    if skip_channels <= 0 or e_sel.size == 0:
        return e_sel, w_sel

    width = _estimate_channel_width(e_sel, w_sel)
    if width is None:
        return e_sel, w_sel

    threshold = float(np.nanmin(e_sel)) + float(skip_channels) * width
    keep = e_sel > threshold
    if not np.any(keep):
        # Do not make autoscale fail for very small files or deliberately
        # low-energy-only selections. In that case, keep the original behavior.
        return e_sel, w_sel

    if w_sel is not None:
        w_sel = np.asarray(w_sel, dtype=float)[keep]
    return e_sel[keep], w_sel


def _autoscale_histogram_limits(
    E_all,
    event_width=None,
    time_stamp=None,
    tmin_rel=None,
    tmax_rel=None,
    exclude_ranges=None,
    skip_low_end: bool = True,
    low_end_skip_channels: int = AUTOSCALE_LOW_END_SKIP_CHANNELS,
    sample_weight=None,
    interval_start=None,
    interval_end=None,
) -> tuple[float, float, float] | None:
    """Return (min, max, bin_width) from finite events in the current time selection.

    The plotted range is expanded by half of the per-event top-hat width when
    available, then the full MAX_BINS resolution is used for the auto bin width.
    Before this range estimation, the lowest channel and nearby channels are
    ignored by default to avoid low-end noise/pedestal counts dominating the
    autoscale result.
    """
    E_all = np.asarray(E_all, dtype=float)
    if E_all.size == 0:
        return None

    mask = np.isfinite(E_all)
    width_use = None
    if event_width is not None:
        width_arr = np.asarray(event_width, dtype=float)
        if width_arr.shape == E_all.shape:
            mask &= np.isfinite(width_arr) & (width_arr > 0.0)
            width_use = width_arr

    if sample_weight is not None:
        weight = np.asarray(sample_weight, dtype=float)
        if weight.shape == E_all.shape:
            mask &= np.isfinite(weight) & (weight > 0.0)
            if interval_start is not None and interval_end is not None:
                t0 = np.asarray(interval_start, dtype=float)
                t1 = np.asarray(interval_end, dtype=float)
                if t0.shape == E_all.shape and t1.shape == E_all.shape:
                    frac = _interval_cover_fraction(
                        t0,
                        t1,
                        tmin_rel=tmin_rel,
                        tmax_rel=tmax_rel,
                        exclude_ranges=exclude_ranges,
                    )
                    if frac.shape == E_all.shape:
                        mask &= np.isfinite(frac) & (frac > 0.0)

    if (interval_start is None or interval_end is None) and (time_stamp is not None) and (tmin_rel is not None) and (tmax_rel is not None):
        ts = np.asarray(time_stamp, dtype=float)
        if ts.shape == E_all.shape:
            mask &= np.isfinite(ts) & (ts >= tmin_rel) & (ts <= tmax_rel)
            if exclude_ranges:
                for t0, t1 in exclude_ranges:
                    mask &= ~((ts >= t0) & (ts <= t1))

    if not np.any(mask):
        return None

    e_sel = E_all[mask]
    w_sel = width_use[mask] if width_use is not None else None

    if skip_low_end:
        e_sel, w_sel = _skip_low_end_autoscale_noise(
            e_sel,
            w_sel,
            skip_channels=int(low_end_skip_channels),
        )

    if e_sel.size == 0:
        return None

    if w_sel is not None:
        e_min = float(np.nanmin(e_sel - 0.5 * w_sel))
        e_max = float(np.nanmax(e_sel + 0.5 * w_sel))
    else:
        e_min = float(np.nanmin(e_sel))
        e_max = float(np.nanmax(e_sel))

    if (not np.isfinite(e_min)) or (not np.isfinite(e_max)):
        return None

    if e_max <= e_min:
        center = 0.5 * (e_min + e_max)
        half_width = 0.5
        if w_sel is not None and np.any(np.isfinite(w_sel)):
            half_width = max(0.5, 0.5 * float(np.nanmedian(w_sel)))
        e_min = center - half_width
        e_max = center + half_width

    span = e_max - e_min
    if (not np.isfinite(span)) or span <= 0.0:
        return None

    bin_width = span / float(MAX_BINS)
    if (not np.isfinite(bin_width)) or bin_width <= 0.0:
        bin_width = max(span, 1.0)

    return float(e_min), float(e_max), float(bin_width)
