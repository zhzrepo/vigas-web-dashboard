from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


class SpectrumLoadContextError(RuntimeError):
    """User-facing load-context validation error."""


@dataclass
class SpectrumLoadContext:
    raw: dict[str, Any]
    sig_path: str
    ch_source: int
    file_type: int
    files: list[str]
    energy_adc: np.ndarray
    energy_cal: np.ndarray
    event_width: np.ndarray
    timestamp: np.ndarray | None
    cache_info: Any
    calibration: dict[str, Any]
    run_start_str: str
    selected_real_time: str
    time_min_str: str
    time_max_str: str
    time_source: str
    time_available: bool
    tmin_rel: float | None
    tmax_rel: float | None
    raw_time_min: str
    raw_time_max: str
    exclude_path: str
    exclude_ranges: list[tuple[float, float]]
    autoscale_requested: bool
    cut_e_min: float
    cut_e_max: float
    bin_width: float
    sample_weight: np.ndarray | None = None
    interval_start: np.ndarray | None = None
    interval_end: np.ndarray | None = None
    n_events_total: float | None = None

    @property
    def time_stamp_for_hist(self) -> np.ndarray | None:
        return self.timestamp if self.time_available else None

    @property
    def cache_note(self) -> str:
        return " from cache" if bool(getattr(self.cache_info, "cache_hit", False)) else ""
