from __future__ import annotations

from typing import Any

import numpy as np

from .common import MessageBuffer, as_float
from .spectrum_service import SpectrumService


class FluxService(SpectrumService):
    """Flux-panel service.

    The data loading, time-window selection, histogramming, and peak fitting are
    inherited from SpectrumService.  Only the ADC-to-photon-number calibration
    differs:

        ph = A * CF * (ADC - B) / (K * E + C)

    where CF is the user-supplied Correction Factor.
    """

    panel_name = "Flux"
    axis_unit = "ph"
    default_cut_min = 0.0
    default_cut_max = 6000.0
    default_bin_width = 1.0
    invalid_range_message = "Invalid flux range or bin width."
    empty_selection_warning = "No events in selected flux/time window; flux spectrum cleared."
    load_success_message = "Flux loaded."
    no_data_message = "No flux spectrum available. Load data first."

    def __init__(self) -> None:
        super().__init__()
        self.messages = MessageBuffer(maxlen=80)
        self.messages.push("Welcome to Flux Web.", with_time=False)

    def load_and_hist(self, raw: dict[str, Any]) -> dict[str, Any]:
        # Legacy method kept for older callers.  Flux histogram loading no longer
        # includes per-event time scatter data.
        return self.load_hist(raw)

    def load_hist(self, raw: dict[str, Any]) -> dict[str, Any]:
        payload = dict(raw or {})
        payload["include_event_series"] = False
        return self._load_and_hist_core(payload)

    def load_time_series(self, raw: dict[str, Any]) -> dict[str, Any]:
        return self._load_time_series_core(raw)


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
        """Use the loaded Flux histogram bin span for default 0/0 fitting.

        Spectrum's default fit range intentionally follows a peak-shape ROI.
        Flux should be different: when the Fit range is left at the UI default
        0/0, fit over the current histogram bin range, i.e. the range produced
        by Auto bin / the currently loaded Flux histogram.
        """
        E_arr = np.asarray(E, dtype=float)
        S_arr = np.asarray(S, dtype=float)
        m = np.isfinite(E_arr) & np.isfinite(S_arr)
        if not np.any(m):
            raise RuntimeError("No finite flux histogram bins are available for fitting.")

        e_bins = E_arr[m]
        fit_min = float(e_min_available) if e_min_available is not None and np.isfinite(float(e_min_available)) else float(np.nanmin(e_bins))
        fit_max = float(e_max_available) if e_max_available is not None and np.isfinite(float(e_max_available)) else float(np.nanmax(e_bins))
        if fit_max <= fit_min:
            raise RuntimeError("Auto-bin flux fit range is invalid.")

        y = np.clip(S_arr[m], 0.0, None)
        if y.size and float(np.nanmax(y)) > 0.0:
            peak_idx = int(np.nanargmax(y))
            peak_center_used = float(e_bins[peak_idx])
        else:
            peak_center_used = 0.5 * (fit_min + fit_max)

        return fit_min, fit_max, {
            "kind": "auto_bin",
            "fit_e_min": float(fit_min),
            "fit_e_max": float(fit_max),
            "peak_center": float(peak_center_used),
            "peak_mode": "auto_bin",
            "source": "current_flux_histogram",
        }

    def _axis_from_adc(self, energy_adc: np.ndarray, raw: dict[str, Any], ch_source: int) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
        flux_E = as_float(raw, "flux_E", 1.0)
        flux_cf = as_float(raw, "flux_CF", as_float(raw, "flux_Ratio", as_float(raw, "flux_ratio", 1.0)))
        flux_A = as_float(raw, "flux_A", 169.0)
        flux_B = as_float(raw, "flux_B", 460.0)
        flux_K = as_float(raw, "flux_K", 0.876)
        flux_C = as_float(raw, "flux_C", 0.022)
        den = flux_K * flux_E + flux_C
        if (not np.isfinite(den)) or abs(den) < 1e-15 or (not np.isfinite(flux_cf)) or abs(flux_cf) < 1e-15:
            raise ValueError("Invalid flux calibration: K * E + C or Correction Factor is zero or non-finite.")

        slope = flux_A * flux_cf / den
        energy_cal = slope * (energy_adc - flux_B)
        event_width = np.full_like(energy_cal, abs(slope), dtype=float)
        return energy_cal, event_width, {
            "flux_E": flux_E,
            "flux_CF": flux_cf,
            "flux_A": flux_A,
            "flux_B": flux_B,
            "flux_K": flux_K,
            "flux_C": flux_C,
            "slope": float(slope),
        }
