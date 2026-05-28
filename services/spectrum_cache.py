from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np

from .spectrum_io import (
    N42BinnedSpectrum,
    _load_n42_binned_file,
    _load_n42_file,
    _load_root_file,
    _load_run_start_real_time_from_n42_files,
)


@dataclass(frozen=True)
class SpectrumEventCacheInfo:
    cache_hit: bool
    key: tuple[Any, ...]
    n42_run_start_str: str = ""
    n42_ch_real_times: dict[int, str] | None = None
    n42_binned: N42BinnedSpectrum | None = None
    n42_load_mode: str = "events"


@dataclass
class _SpectrumEventCacheEntry:
    energy_adc: np.ndarray | None
    timestamp: np.ndarray | None
    n42_run_start_str: str = ""
    n42_ch_real_times: dict[int, str] | None = None
    n42_binned: N42BinnedSpectrum | None = None
    n42_load_mode: str = "events"


_CACHE_LOCK = Lock()
_CACHE_MAX_ENTRIES = 8
_EVENT_CACHE: "OrderedDict[tuple[Any, ...], _SpectrumEventCacheEntry]" = OrderedDict()


def _file_fingerprint(files: list[str]) -> tuple[tuple[str, int, int], ...]:
    """Return a cache fingerprint that changes when input files change."""
    items: list[tuple[str, int, int]] = []
    for fp in files or []:
        path = Path(fp)
        try:
            st = path.stat()
            items.append((str(path.resolve()), int(st.st_mtime_ns), int(st.st_size)))
        except Exception:
            items.append((str(path), -1, -1))
    return tuple(items)


def make_spectrum_event_cache_key(files: list[str], file_type: int, n42_load_mode: str = "events") -> tuple[Any, ...]:
    mode = str(n42_load_mode or "events") if int(file_type) == 1 else "events"
    return (int(file_type), mode, _file_fingerprint(list(files or [])))


def clear_spectrum_event_cache() -> None:
    with _CACHE_LOCK:
        _EVENT_CACHE.clear()


def _copy_array(arr: np.ndarray | None) -> np.ndarray | None:
    if arr is None:
        return None
    return np.asarray(arr).copy()


def _copy_n42_binned(spec: N42BinnedSpectrum | None) -> N42BinnedSpectrum | None:
    if spec is None:
        return None
    return spec.copy()


def _make_info(cache_hit: bool, key: tuple[Any, ...], entry: _SpectrumEventCacheEntry) -> SpectrumEventCacheInfo:
    return SpectrumEventCacheInfo(
        cache_hit=cache_hit,
        key=key,
        n42_run_start_str=entry.n42_run_start_str,
        n42_ch_real_times=dict(entry.n42_ch_real_times or {}),
        n42_binned=_copy_n42_binned(entry.n42_binned),
        n42_load_mode=str(entry.n42_load_mode or "events"),
    )


def get_cached_spectrum_events(
    files: list[str],
    file_type: int,
    *,
    force_reload: bool = False,
    n42_load_mode: str = "events",
) -> tuple[np.ndarray | None, np.ndarray | None, SpectrumEventCacheInfo]:
    """Load ROOT/N42 arrays with a small file-metadata cache.

    For ROOT files the cache stores one calibrated ADC value per event.  For N42
    files, callers can request either the legacy pseudo-event expansion
    (``n42_load_mode='events'``) or a compact binned representation
    (``n42_load_mode='binned'``).  The compact representation is used by static
    spectrum histograms so a channel count is projected by energy-cover fraction
    instead of being expanded into many duplicate pseudo-events.
    """
    mode = str(n42_load_mode or "events").lower()
    if mode not in {"events", "binned"}:
        mode = "events"
    key = make_spectrum_event_cache_key(files, file_type, mode)
    if not force_reload:
        with _CACHE_LOCK:
            entry = _EVENT_CACHE.get(key)
            if entry is not None:
                _EVENT_CACHE.move_to_end(key)
                return _copy_array(entry.energy_adc), _copy_array(entry.timestamp), _make_info(True, key, entry)

    if int(file_type) == 0:
        energy_adc, timestamp = _load_root_file(files)
        n42_run_start_str = ""
        n42_ch_real_times: dict[int, str] = {}
        n42_binned = None
        stored_mode = "events"
    elif int(file_type) == 1:
        n42_run_start_str, n42_ch_real_times = _load_run_start_real_time_from_n42_files(files)
        stored_mode = mode
        if mode == "binned":
            n42_binned = _load_n42_binned_file(files)
            if n42_binned is None:
                energy_adc, timestamp = None, None
            else:
                energy_adc = np.asarray(n42_binned.channel_adc, dtype=float)
                timestamp = 0.5 * (np.asarray(n42_binned.interval_start, dtype=float) + np.asarray(n42_binned.interval_end, dtype=float))
        else:
            energy_adc, timestamp = _load_n42_file(files)
            n42_binned = None
    else:
        energy_adc, timestamp = None, None
        n42_run_start_str = ""
        n42_ch_real_times = {}
        n42_binned = None
        stored_mode = "events"

    entry = _SpectrumEventCacheEntry(
        energy_adc=_copy_array(energy_adc),
        timestamp=_copy_array(timestamp),
        n42_run_start_str=n42_run_start_str,
        n42_ch_real_times=dict(n42_ch_real_times or {}),
        n42_binned=_copy_n42_binned(n42_binned),
        n42_load_mode=stored_mode,
    )
    with _CACHE_LOCK:
        _EVENT_CACHE[key] = entry
        _EVENT_CACHE.move_to_end(key)
        while len(_EVENT_CACHE) > _CACHE_MAX_ENTRIES:
            _EVENT_CACHE.popitem(last=False)

    info = _make_info(False, key, entry)
    return _copy_array(energy_adc), _copy_array(timestamp), info
