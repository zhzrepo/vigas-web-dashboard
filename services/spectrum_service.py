from __future__ import annotations

import threading
from typing import Any

import numpy as np

from .common import MessageBuffer, as_float, as_int, clean_str, finite_float_list
from .spectrum_cache import get_cached_spectrum_events
from .spectrum_fit import _auto_emg_roi, _fit_peak, _incident_energy_rb, _parse_float_array
from .spectrum_histogram import _autoscale_histogram_limits, _empty_hist, _make_hist
from .spectrum_load_context import SpectrumLoadContext, SpectrumLoadContextError
from .spectrum_io import (
    _average_real_time_str,
    _load_breakdown_file,
    _load_run_start_real_time,
    _max_real_time_str,
    _resolve_data_file,
)
from .spectrum_regularization import build_regular_options_from_raw
from .spectrum_scan import _as_bool
from .spectrum_scan_service import SpectrumFitScanMixin
from .spectrum_time import (
    _format_duration_seconds,
    _normalize_time_str,
    _seconds_since,
    _time_str_since,
    _timestep_str_to_sec,
)


class SpectrumService(SpectrumFitScanMixin):
    """Single-channel histogram service for the Flask UI.

    Spectrum and Flux share the same data-loading, time-window, histogram, and
    peak-fitting flow.  Subclasses only need to override the ADC-to-axis
    calibration and a few labels/defaults.
    """

    panel_name = "Spectrum"
    axis_unit = "keV"
    default_cut_min = 100.0
    default_cut_max = 6000.0
    default_bin_width = 1.0
    invalid_range_message = "Invalid energy range or bin width."
    empty_selection_warning = "No events in selected energy/time window; spectrum cleared."
    load_success_message = "Spectrum loaded."
    no_data_message = "No spectrum available. Load data first."

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._energy_adc: np.ndarray | None = None
        self._energy_cal: np.ndarray | None = None
        self._event_width: np.ndarray | None = None
        self._timestamp: np.ndarray | None = None
        self._n_events_total: float = 0.0
        self._e_axis: np.ndarray | None = None
        self._spec: np.ndarray | None = None
        self._last_fit_mean: np.ndarray | None = None
        self._last_fit_rms: np.ndarray | None = None
        self._time_start_str = ""
        self._time_real_str = ""
        self._time_min_str = ""
        self._time_max_str = ""
        self._time_source = ""
        self._time_exclude_ranges: list[tuple[float, float]] = []
        self._state = "IDLE"
        self.messages = MessageBuffer(maxlen=80)
        self.messages.push(f"Welcome to {self.panel_name} Web.", with_time=False)
        self._fit_scan_lock = threading.Lock()
        self._fit_scan_job: dict[str, Any] | None = None
        self._fit_scan_cancel_event: threading.Event | None = None
        self._fit_scan_thread: threading.Thread | None = None

    def _set_state(self, state: str) -> None:
        with self._lock:
            self._state = state

    def _enter_running(self) -> bool:
        with self._lock:
            if self._state == "RUNNING":
                return False
            self._state = "RUNNING"
            return True

    def status(self) -> dict[str, Any]:
        with self._lock:
            n = int(round(self._n_events_total)) if self._n_events_total else (0 if self._energy_cal is None else int(self._energy_cal.size))
            state = self._state
            time_start = self._time_start_str
            time_real = self._time_real_str
            time_min = self._time_min_str
            time_max = self._time_max_str
            time_source = self._time_source
        return {
            "ok": True,
            "state": state,
            "n_events": n,
            "message": self.messages.text(),
            "time_start": time_start,
            "time_real": time_real,
            "time_min": time_min,
            "time_max": time_max,
            "time_source": time_source,
        }

    @staticmethod
    def calibration_map() -> dict[int, tuple[float, float]]:
        return {0: (0.0, 1.0), 1: (-1.466, 0.4761), 2: (2.243, 0.4142), 3: (3.293, 0.5640), 4: (3.865, 0.6497), 5: (0.0, 1.0), 6: (0.0, 1.0), 7: (0.0, 1.0), 8: (0.0, 1.0)}

    @classmethod
    def calibration_for_channel(cls, ch_source: int) -> tuple[float, float] | None:
        return cls.calibration_map().get(int(ch_source))

    def _axis_from_adc(self, energy_adc: np.ndarray, raw: dict[str, Any], ch_source: int) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
        if "cal_c0" in raw or "cal_c1" in raw:
            c0 = as_float(raw, "cal_c0", 0.0)
            c1 = as_float(raw, "cal_c1", 1.0)
        else:
            c0, c1 = self.calibration_map().get(ch_source, (0.0, 1.0))
        energy_cal = c1 * energy_adc + c0
        event_width = np.full_like(energy_cal, abs(c1), dtype=float)
        return energy_cal, event_width, {"cal_c0": float(c0), "cal_c1": float(c1)}

    def load_and_hist(self, raw: dict[str, Any]) -> dict[str, Any]:
        return self._load_and_hist_core(raw)

    def _prepare_load_context(self, raw: dict[str, Any]) -> SpectrumLoadContext:
        """Resolve files, calibration, time window, exclusions, and bin limits once.

        Histogram and time-series endpoints share this preparation step.  Keeping
        the work in one place prevents Spectrum and Flux from drifting apart when
        metadata, autoscale, or time-window behavior changes.
        """
        raw = dict(raw or {})
        sig_path = clean_str(raw.get("sig_path", raw.get("file_path", "")))
        ch_source = as_int(raw, "ch_source", as_int(raw, "channel", 0))
        file_type = as_int(raw, "file_type", 0)
        files = _resolve_data_file(sig_path, ch_source, file_type)
        if not files:
            raise SpectrumLoadContextError("No matching data files found.")

        force_reload = _as_bool(raw.get("force_reload", False))
        n42_load_mode = clean_str(raw.get("_n42_load_mode", "events")).lower() or "events"
        energy_adc, timestamp, cache_info = get_cached_spectrum_events(
            files,
            file_type,
            force_reload=force_reload,
            n42_load_mode=n42_load_mode,
        )
        if energy_adc is None:
            raise SpectrumLoadContextError(f"Failed to load {self.panel_name.lower()} data.")

        energy_cal, event_width, calibration = self._axis_from_adc(energy_adc, raw, ch_source)

        sample_weight = None
        interval_start = None
        interval_end = None
        n_events_total = float(energy_cal.size)
        n42_binned = getattr(cache_info, "n42_binned", None)
        if file_type == 1 and n42_binned is not None:
            sample_weight = np.asarray(n42_binned.counts, dtype=float)
            interval_start = np.asarray(n42_binned.interval_start, dtype=float)
            interval_end = np.asarray(n42_binned.interval_end, dtype=float)
            if sample_weight.shape == energy_cal.shape:
                n_events_total = float(np.sum(sample_weight))
            else:
                sample_weight = None
                interval_start = None
                interval_end = None

        if file_type == 1:
            run_start_str = cache_info.n42_run_start_str or ""
            ch_real_times = dict(cache_info.n42_ch_real_times or {})
            time_source = "n42" if run_start_str else ""
            if not run_start_str:
                run_start_str, ch_real_times, time_source = _load_run_start_real_time(sig_path)
        else:
            run_start_str, ch_real_times, time_source = _load_run_start_real_time(sig_path)

        time_available = timestamp is not None and np.asarray(timestamp).shape == energy_cal.shape
        if not run_start_str and time_available:
            # Fallback for files with timestamps but without CoMPASS txt metadata.
            run_start_str = "1970/01/01 00:00:00"
            time_source = "timestamp"
        if not run_start_str:
            run_start_str = ""

        if time_source == "n42":
            selected_real_time = _average_real_time_str(ch_real_times, default="")
        else:
            selected_real_time = _max_real_time_str(ch_real_times, default="")
        if not selected_real_time and time_available:
            try:
                selected_real_time = _format_duration_seconds(float(np.nanmax(timestamp)))
            except Exception:
                selected_real_time = ""
        if not selected_real_time:
            selected_real_time = "00:00:00"

        real_time_secs = _timestep_str_to_sec(selected_real_time)
        if real_time_secs is None:
            real_time_secs = 0.0

        default_time_min = run_start_str
        default_time_max = _time_str_since(run_start_str, real_time_secs) if run_start_str else ""

        reset_time_window = bool(raw.get("reset_time_window", False))
        raw_time_min = "" if reset_time_window else clean_str(raw.get("time_min_str", ""))
        raw_time_max = "" if reset_time_window else clean_str(raw.get("time_max_str", ""))
        time_min_str = _normalize_time_str(raw_time_min) if raw_time_min else default_time_min
        time_max_str = _normalize_time_str(raw_time_max) if raw_time_max else default_time_max

        tmin_rel = tmax_rel = None
        if time_available and run_start_str and time_min_str and time_max_str:
            tmin_rel = _seconds_since(run_start_str, time_min_str)
            tmax_rel = _seconds_since(run_start_str, time_max_str)
            if tmin_rel is None or tmax_rel is None:
                raise SpectrumLoadContextError("Invalid Time Min or Time Max.")
            if tmax_rel < tmin_rel:
                tmin_rel, tmax_rel = tmax_rel, tmin_rel
                time_min_str, time_max_str = time_max_str, time_min_str

        exclude_path = clean_str(raw.get("exclude_path", ""))
        exclude_ranges = _load_breakdown_file(exclude_path, run_start_str) if exclude_path else []

        autoscale_requested = bool(raw.get("autoscale", raw.get("auto_scale", False)))
        cut_e_min = as_float(raw, "cut_e_min", self.default_cut_min)
        cut_e_max = as_float(raw, "cut_e_max", self.default_cut_max)
        bin_width = as_float(raw, "bin_width", self.default_bin_width)
        if autoscale_requested:
            auto_limits = _autoscale_histogram_limits(
                energy_cal,
                event_width,
                time_stamp=timestamp if time_available else None,
                tmin_rel=tmin_rel,
                tmax_rel=tmax_rel,
                exclude_ranges=exclude_ranges,
                sample_weight=sample_weight,
                interval_start=interval_start,
                interval_end=interval_end,
            )
            if auto_limits is None:
                raise SpectrumLoadContextError("Autoscale failed: no finite events in the current time selection.")
            cut_e_min, cut_e_max, bin_width = auto_limits

        return SpectrumLoadContext(
            raw=raw,
            sig_path=sig_path,
            ch_source=ch_source,
            file_type=file_type,
            files=files,
            energy_adc=energy_adc,
            energy_cal=energy_cal,
            event_width=event_width,
            timestamp=timestamp,
            cache_info=cache_info,
            calibration=calibration,
            run_start_str=run_start_str,
            selected_real_time=selected_real_time,
            time_min_str=time_min_str,
            time_max_str=time_max_str,
            time_source=time_source,
            time_available=bool(time_available),
            tmin_rel=tmin_rel,
            tmax_rel=tmax_rel,
            raw_time_min=raw_time_min,
            raw_time_max=raw_time_max,
            exclude_path=exclude_path,
            exclude_ranges=exclude_ranges,
            autoscale_requested=bool(autoscale_requested),
            cut_e_min=float(cut_e_min),
            cut_e_max=float(cut_e_max),
            bin_width=float(bin_width),
            sample_weight=sample_weight,
            interval_start=interval_start,
            interval_end=interval_end,
            n_events_total=n_events_total,
        )

    @staticmethod
    def _build_event_series_for_plot(
        axis_values: np.ndarray,
        timestamps: np.ndarray | None,
        *,
        cut_min: float,
        cut_max: float,
        tmin_rel: float | None,
        tmax_rel: float | None,
        exclude_ranges: list[tuple[float, float]] | None,
    ) -> dict[str, Any]:
        """Return per-event axis values and relative timestamps for scatter plots.

        This is intentionally separate from histogramming: the histogram keeps the
        calibrated top-hat channel-width treatment, while the time plot shows the
        calibrated value of each selected event against its DAQ timestamp.
        """
        values = np.asarray(axis_values, dtype=float)
        if timestamps is None:
            return {"event_time_rel": [], "event_axis_values": [], "n_event_points": 0}

        ts = np.asarray(timestamps, dtype=float)
        if values.size == 0 or ts.shape != values.shape:
            return {"event_time_rel": [], "event_axis_values": [], "n_event_points": 0}

        mask = np.isfinite(values) & np.isfinite(ts)
        if tmin_rel is not None and tmax_rel is not None:
            mask &= (ts >= float(tmin_rel)) & (ts <= float(tmax_rel))
            if exclude_ranges:
                for t0, t1 in exclude_ranges:
                    mask &= ~((ts >= float(t0)) & (ts <= float(t1)))

        if np.isfinite(cut_min) and np.isfinite(cut_max) and float(cut_max) > float(cut_min):
            mask &= (values >= float(cut_min)) & (values <= float(cut_max))

        if not np.any(mask):
            return {"event_time_rel": [], "event_axis_values": [], "n_event_points": 0}

        ts_sel = ts[mask]
        val_sel = values[mask]
        order = np.argsort(ts_sel, kind="mergesort")
        ts_sel = ts_sel[order]
        val_sel = val_sel[order]
        return {
            "event_time_rel": finite_float_list(ts_sel),
            "event_axis_values": finite_float_list(val_sel),
            "n_event_points": int(ts_sel.size),
        }

    def _load_time_series_core(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Load calibrated per-event values for time scatter plots only.

        This endpoint intentionally does not build or return histogram arrays.
        Every selected event is returned in timestamp order; no sampling and no
        time-bin aggregation are applied.
        """
        if not self._enter_running():
            return {"ok": False, "state": "RUNNING", "message": f"{self.panel_name} is already running."}

        try:
            payload = dict(raw or {})
            payload["_n42_load_mode"] = "events"
            ctx = self._prepare_load_context(payload)
            series = self._build_event_series_for_plot(
                ctx.energy_cal,
                ctx.time_stamp_for_hist,
                cut_min=ctx.cut_e_min,
                cut_max=ctx.cut_e_max,
                tmin_rel=ctx.tmin_rel,
                tmax_rel=ctx.tmax_rel,
                exclude_ranges=ctx.exclude_ranges,
            )

            with self._lock:
                self._energy_adc = ctx.energy_adc
                self._energy_cal = ctx.energy_cal
                self._event_width = ctx.event_width
                self._timestamp = ctx.timestamp
                self._n_events_total = float(ctx.n_events_total if ctx.n_events_total is not None else ctx.energy_adc.size)
                # A time-series load does not produce a histogram.  Clear the
                # histogram/fit cache so a later Fit cannot accidentally reuse a
                # stale spectrum from a different Flux view or time window.
                self._e_axis = None
                self._spec = None
                self._last_fit_mean = None
                self._last_fit_rms = None
                self._time_start_str = ctx.run_start_str
                self._time_real_str = ctx.selected_real_time
                self._time_min_str = ctx.time_min_str
                self._time_max_str = ctx.time_max_str
                self._time_source = ctx.time_source
                self._time_exclude_ranges = ctx.exclude_ranges
                self._state = "DONE"

            warnings = []
            if not ctx.time_available and (ctx.raw_time_min or ctx.raw_time_max or ctx.exclude_path):
                warnings.append("Timestamp data are unavailable; time window/exclusion was ignored.")
            if not ctx.time_available:
                warnings.append("Timestamp data are unavailable; time scatter is empty.")
            elif int(series.get("n_event_points", 0) or 0) == 0:
                warnings.append("No events in selected flux/time window; time scatter is empty.")
            warning = " ".join(warnings)
            n_events_display = int(round(ctx.n_events_total if ctx.n_events_total is not None else ctx.energy_adc.size))
            self.messages.push(f"Loaded {n_events_display} events from {len(ctx.files)} file(s){ctx.cache_note} for time scatter.")

            response = {
                "ok": True,
                "state": "DONE",
                "message": f"{self.panel_name} time series loaded.",
                "n_events": n_events_display,
                "n_selected": int(series.get("n_event_points", 0) or 0),
                "files": ctx.files,
                "time_start": ctx.run_start_str,
                "time_real": ctx.selected_real_time,
                "time_min": ctx.time_min_str,
                "time_max": ctx.time_max_str,
                "time_min_rel": None if ctx.tmin_rel is None else float(ctx.tmin_rel),
                "time_max_rel": None if ctx.tmax_rel is None else float(ctx.tmax_rel),
                "time_source": ctx.time_source,
                "time_available": bool(ctx.time_available),
                "cut_e_min": float(ctx.cut_e_min),
                "cut_e_max": float(ctx.cut_e_max),
                "bin_width": float(ctx.bin_width),
                "autoscale": bool(ctx.autoscale_requested),
                "exclude_count": len(ctx.exclude_ranges),
                "warning": warning,
            }
            response.update(series)
            if ctx.calibration:
                response["calibration"] = ctx.calibration
            return response
        except SpectrumLoadContextError as exc:
            message = str(exc)
            self._set_state("ERROR")
            self.messages.push(message)
            return {"ok": False, "state": "ERROR", "message": message}
        except Exception as exc:
            message = f"{self.panel_name} time-series load failed: {exc!r}"
            self._set_state("ERROR")
            self.messages.push(message)
            return {"ok": False, "state": "ERROR", "message": repr(exc)}

    def _load_and_hist_core(self, raw: dict[str, Any]) -> dict[str, Any]:
        if not self._enter_running():
            return {"ok": False, "state": "RUNNING", "message": f"{self.panel_name} is already running."}

        try:
            payload = dict(raw or {})
            if as_int(payload, "file_type", 0) == 1 and not bool(payload.get("include_event_series", False)):
                payload["_n42_load_mode"] = "binned"
            ctx = self._prepare_load_context(payload)
            S, E = _make_hist(
                ctx.energy_cal,
                ctx.cut_e_min,
                ctx.cut_e_max,
                ctx.bin_width,
                ctx.event_width,
                time_stamp=ctx.time_stamp_for_hist,
                tmin_rel=ctx.tmin_rel,
                tmax_rel=ctx.tmax_rel,
                exclude_ranges=ctx.exclude_ranges,
                sample_weight=ctx.sample_weight,
                interval_start=ctx.interval_start,
                interval_end=ctx.interval_end,
            )
            empty_selection_warning = ""
            if S is None or E is None:
                S, E = _empty_hist(ctx.cut_e_min, ctx.cut_e_max, ctx.bin_width)
                if S is None or E is None:
                    raise SpectrumLoadContextError(self.invalid_range_message)
                empty_selection_warning = self.empty_selection_warning

            with self._lock:
                self._energy_adc = ctx.energy_adc
                self._energy_cal = ctx.energy_cal
                self._event_width = ctx.event_width
                self._timestamp = ctx.timestamp
                self._n_events_total = float(ctx.n_events_total if ctx.n_events_total is not None else ctx.energy_adc.size)
                self._e_axis = E
                self._spec = S
                self._last_fit_mean = None
                self._last_fit_rms = None
                self._time_start_str = ctx.run_start_str
                self._time_real_str = ctx.selected_real_time
                self._time_min_str = ctx.time_min_str
                self._time_max_str = ctx.time_max_str
                self._time_source = ctx.time_source
                self._time_exclude_ranges = ctx.exclude_ranges
                self._state = "DONE"

            n_selected = float(np.sum(S))
            warnings = []
            if empty_selection_warning:
                warnings.append(empty_selection_warning)
            if not ctx.time_available and (ctx.raw_time_min or ctx.raw_time_max or ctx.exclude_path):
                warnings.append("Timestamp data are unavailable; time window/exclusion was ignored.")
            warning = " ".join(warnings)
            n_events_display = int(round(ctx.n_events_total if ctx.n_events_total is not None else ctx.energy_adc.size))
            unit_label = "counts" if ctx.sample_weight is not None else "events"
            self.messages.push(f"Loaded {n_events_display} {unit_label} from {len(ctx.files)} file(s){ctx.cache_note}.")

            response = {
                "ok": True,
                "state": "DONE",
                "message": self.load_success_message,
                "e_axis": finite_float_list(E),
                "spectrum": finite_float_list(S),
                "n_events": n_events_display,
                "n_selected": n_selected,
                "files": ctx.files,
                "time_start": ctx.run_start_str,
                "time_real": ctx.selected_real_time,
                "time_min": ctx.time_min_str,
                "time_max": ctx.time_max_str,
                "time_min_rel": None if ctx.tmin_rel is None else float(ctx.tmin_rel),
                "time_max_rel": None if ctx.tmax_rel is None else float(ctx.tmax_rel),
                "time_source": ctx.time_source,
                "time_available": bool(ctx.time_available),
                "cut_e_min": float(ctx.cut_e_min),
                "cut_e_max": float(ctx.cut_e_max),
                "bin_width": float(ctx.bin_width),
                "autoscale": bool(ctx.autoscale_requested),
                "exclude_count": len(ctx.exclude_ranges),
                "warning": warning,
            }
            if bool(ctx.raw.get("include_event_series", False)):
                response.update(self._build_event_series_for_plot(
                    ctx.energy_cal,
                    ctx.time_stamp_for_hist,
                    cut_min=float(ctx.cut_e_min),
                    cut_max=float(ctx.cut_e_max),
                    tmin_rel=ctx.tmin_rel,
                    tmax_rel=ctx.tmax_rel,
                    exclude_ranges=ctx.exclude_ranges,
                ))
            if ctx.calibration:
                response["calibration"] = ctx.calibration
            return response
        except SpectrumLoadContextError as exc:
            message = str(exc)
            self._set_state("ERROR")
            self.messages.push(message)
            return {"ok": False, "state": "ERROR", "message": message}
        except Exception as exc:
            message = f"{self.panel_name} load failed: {exc!r}"
            self._set_state("ERROR")
            self.messages.push(message)
            return {"ok": False, "state": "ERROR", "message": repr(exc)}


    def fit(self, raw: dict[str, Any]) -> dict[str, Any]:
        return self._fit_core(raw)

    def _resolve_default_fit_range(
        self,
        E: np.ndarray,
        S: np.ndarray,
        *,
        peak_center: float = 0.0,
        e_min_available: float | None = None,
        e_max_available: float | None = None,
        mode: int = 0,
    ) -> tuple[float, float, dict[str, Any] | None]:
        """Resolve the panel-specific automatic fit range for UI default 0/0.

        Spectrum keeps the shape-based ROI logic.  Flux overrides this hook so
        its default range follows the loaded histogram/auto-bin range instead
        of the spectrum peak ROI.
        """
        auto_roi_info = _auto_emg_roi(
            E,
            S,
            peak_center=peak_center,
        )
        return float(auto_roi_info["fit_e_min"]), float(auto_roi_info["fit_e_max"]), auto_roi_info

    def _fit_core(self, raw: dict[str, Any]) -> dict[str, Any]:
        if not self._enter_running():
            return {"ok": False, "state": "RUNNING", "message": f"{self.panel_name} is already running."}

        with self._lock:
            E = None if self._e_axis is None else self._e_axis.copy()
            S = None if self._spec is None else self._spec.copy()
        if E is None or S is None:
            self._set_state("ERROR")
            return {"ok": False, "state": "ERROR", "message": self.no_data_message}
        try:
            e_finite = E[np.isfinite(E)]
            if e_finite.size == 0:
                raise RuntimeError("No finite x-axis values are available for fitting.")
            e_min_available = float(np.nanmin(e_finite))
            e_max_available = float(np.nanmax(e_finite))

            raw_fit_min = as_float(raw, "fit_e_min", e_min_available)
            raw_fit_max = as_float(raw, "fit_e_max", e_max_available)
            default_fit_range = (
                np.isfinite(raw_fit_min)
                and np.isfinite(raw_fit_max)
                and abs(float(raw_fit_min)) < 1e-15
                and abs(float(raw_fit_max)) < 1e-15
            )
            mode = as_int(raw, "fit_mode", 0)
            peak_center = as_float(raw, "fit_peak_center", 0.0)
            auto_roi_info = None
            if default_fit_range:
                # Treat the UI default "0, 0" as a deterministic automatic
                # panel-specific range.  Spectrum uses its shape-based ROI;
                # Flux overrides this hook to use the current histogram/auto-bin
                # range instead.
                fit_min, fit_max, auto_roi_info = self._resolve_default_fit_range(
                    E,
                    S,
                    peak_center=peak_center,
                    e_min_available=e_min_available,
                    e_max_available=e_max_available,
                    mode=mode,
                )
            else:
                fit_min = float(raw_fit_min)
                fit_max = float(raw_fit_max)
                if fit_max <= fit_min:
                    fit_max = e_max_available
            raw_plot_min = as_float(raw, "fit_plot_e_min", 0.0)
            raw_plot_max = as_float(raw, "fit_plot_e_max", 0.0)
            default_fit_curve_range = (
                np.isfinite(raw_plot_min)
                and np.isfinite(raw_plot_max)
                and abs(float(raw_plot_min)) < 1e-15
                and abs(float(raw_plot_max)) < 1e-15
            )
            if default_fit_curve_range or not np.isfinite(raw_plot_min) or not np.isfinite(raw_plot_max) or raw_plot_max <= raw_plot_min:
                fit_curve_min = float(fit_min)
                fit_curve_max = float(fit_max)
            else:
                fit_curve_min = float(raw_plot_min)
                fit_curve_max = float(raw_plot_max)

            fit_linear = _as_bool(raw.get("fit_linear", True), default=True)
            fit_wls = _as_bool(raw.get("fit_wls", False), default=False)
            peak_guesses: list[float] = []

            regular_mu_peak = (
                float(peak_center)
                if np.isfinite(peak_center) and peak_center > 0
                else (float(auto_roi_info["peak_center"]) if auto_roi_info else 0.5 * (fit_min + fit_max))
            )
            regular_options = build_regular_options_from_raw(raw, mode=mode, mu_peak=regular_mu_peak)

            res = _fit_peak(
                E,
                S,
                fit_min,
                fit_max,
                mode,
                peak_guesses=peak_guesses,
                linear=fit_linear,
                wls=fit_wls,
                regular_options=regular_options,
                curve_e_min=fit_curve_min,
                curve_e_max=fit_curve_max,
            )
            with self._lock:
                self._last_fit_mean = np.asarray(res["mean"], dtype=float).copy()
                self._last_fit_rms = np.asarray(res["rms"], dtype=float).copy()
            self.messages.push(f"Fit completed: mean={', '.join(f'{v:.6g}' for v in res['mean'])} {self.axis_unit}")
            self._set_state("DONE")
            return {
                "ok": True,
                "state": "DONE",
                "message": "Fit completed.",
                "e_axis": finite_float_list(E),
                "fit_curve": finite_float_list(res["y_fit"]),
                "peaks": res["peaks"],
                "fit_bg_x0": float(res.get("bg_x0", float("nan"))),
                "fit_linear": bool(res.get("linear", False)),
                "fit_wls": bool(res.get("wls", False)),
                "fit_mode": int(res.get("mode", mode)),
                "fit_e_min": float(res.get("fit_e_min_used", fit_min)),
                "fit_e_max": float(res.get("fit_e_max_used", fit_max)),
                "fit_e_min_candidate": float(fit_min),
                "fit_e_max_candidate": float(fit_max),
                "fit_range_was_default": bool(default_fit_range),
                "fit_auto_roi": auto_roi_info,
                "regularization": res.get("regularization", {"enabled": False}),
                "fit_plot_e_min": float(raw_plot_min),
                "fit_plot_e_max": float(raw_plot_max),
                "fit_curve_e_min": float(res.get("fit_curve_e_min_used", fit_curve_min)),
                "fit_curve_e_max": float(res.get("fit_curve_e_max_used", fit_curve_max)),
                "fit_curve_range_was_default": bool(default_fit_curve_range),
                "fit_mean": finite_float_list(res["mean"]),
                "fit_rms": finite_float_list(res["rms"]),
                "fit_rb": finite_float_list(res["rb"]),
            }
        except Exception as exc:
            self._set_state("ERROR")
            self.messages.push(f"Fit failed: {exc!r}")
            return {"ok": False, "state": "ERROR", "message": repr(exc)}

    def calculate_incident(self, raw: dict[str, Any]) -> dict[str, Any]:
        theta_list = _parse_float_array(raw.get("theta_deg", "30.0")) or [30.0]
        fit_mean = _parse_float_array(raw.get("fit_mean", []))
        fit_rms = _parse_float_array(raw.get("fit_rms", []))

        if not fit_mean or not fit_rms:
            with self._lock:
                mean_cached = None if self._last_fit_mean is None else self._last_fit_mean.copy()
                rms_cached = None if self._last_fit_rms is None else self._last_fit_rms.copy()
            if mean_cached is not None:
                fit_mean = list(np.asarray(mean_cached, dtype=float).ravel())
            if rms_cached is not None:
                fit_rms = list(np.asarray(rms_cached, dtype=float).ravel())

        if not fit_mean:
            return {"ok": False, "state": self.status().get("state", "IDLE"), "message": "No fit results available."}
        if not fit_rms:
            fit_rms = [float("nan")] * len(fit_mean)

        ch_source = as_int(raw, "ch_source", as_int(raw, "channel", 0))
        E_inc, E_rb = _incident_energy_rb(fit_mean, fit_rms, theta_list, ch_source=ch_source)
        return {
            "ok": True,
            "state": self.status().get("state", "IDLE"),
            "message": "Calculation updated.",
            "e_incident": finite_float_list(E_inc),
            "e_incident_rb": finite_float_list(E_rb),
        }
