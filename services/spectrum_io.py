from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from datetime import datetime

import numpy as np

try:
    import uproot  # type: ignore
except Exception:  # pragma: no cover - optional runtime dependency
    uproot = None

from .common import clean_str
from .spectrum_histogram import MAX_BINS


@dataclass
class N42BinnedSpectrum:
    """Compact representation of one or more N42 accumulated spectra.

    ``channel_adc`` stores calibrated-channel centers in ADC-channel units.
    ``counts`` stores the corresponding delta counts.  For a sequence of
    accumulated snapshots, counts are converted to non-negative increments and
    assigned to their acquisition interval [interval_start, interval_end].
    """

    channel_adc: np.ndarray
    counts: np.ndarray
    interval_start: np.ndarray
    interval_end: np.ndarray

    @property
    def total_counts(self) -> float:
        if self.counts is None:
            return 0.0
        return float(np.sum(np.asarray(self.counts, dtype=float)))

    def copy(self) -> "N42BinnedSpectrum":
        return N42BinnedSpectrum(
            channel_adc=np.asarray(self.channel_adc).copy(),
            counts=np.asarray(self.counts).copy(),
            interval_start=np.asarray(self.interval_start).copy(),
            interval_end=np.asarray(self.interval_end).copy(),
        )

from .spectrum_time import (
    _format_datetime,
    _format_duration_seconds,
    _normalize_duration_str,
    _normalize_time_str,
    _parse_run_datetime,
    _seconds_since,
    _timestep_str_to_sec,
)


def _xml_find_first(elem, tag: str):
    if elem is None:
        return None
    out = elem.find(f".//{tag}")
    if out is None:
        out = elem.find(f".//{{*}}{tag}")
    return out



def _channel_from_filename(file_path: str) -> Optional[int]:
    name = os.path.basename(str(file_path or ""))
    m = re.search(r"CH(\d+)@", name, flags=re.IGNORECASE)
    if not m:
        return None
    try:
        return int(m.group(1))
    except Exception:
        return None

def _resolve_data_file(base_path: str, ch_source: int, file_type: int) -> list[str]:
    base_path = clean_str(base_path)
    if not base_path:
        return []
    ch_source = int(ch_source)

    if file_type == 0:
        prefix = f"DataR_CH{ch_source}@"
        suffix = ".root"
    elif file_type == 1:
        prefix = f"CH{ch_source}@"
        suffix = ".n42"
    else:
        return []

    p = Path(base_path)
    if p.is_dir():
        files = [str(p / f) for f in os.listdir(p) if f.startswith(prefix) and f.endswith(suffix)]
        return sorted(files)
    if p.is_file() and p.name.endswith(suffix):
        return [str(p)]
    return []


def _load_root_file(datafiles: list[str]) -> tuple[np.ndarray | None, np.ndarray | None]:
    if uproot is None:
        raise RuntimeError("uproot is not installed. Install requirements.txt first.")
    energies = []
    timestamps = []
    have_all_ts = True
    for fp in datafiles:
        try:
            with uproot.open(fp) as f:
                tree = f["Data_R"]
                energy = np.asarray(tree["Energy"].array(library="np"), dtype=float)
                if energy.size == 0:
                    continue
                energies.append(energy)
                try:
                    ts = np.asarray(tree["Timestamp"].array(library="np"), dtype=float) * 1e-12
                    if ts.shape == energy.shape:
                        timestamps.append(ts)
                    else:
                        have_all_ts = False
                except Exception:
                    have_all_ts = False
        except Exception:
            continue
    if not energies:
        return None, None
    energy_all = np.concatenate(energies)
    ts_all = np.concatenate(timestamps) if have_all_ts and len(timestamps) == len(energies) else None
    return energy_all, ts_all



def _load_breakdown_file(file_path: str, run_start_str: str) -> list[tuple[float, float]]:
    """Load exclusion windows as absolute time ranges and convert to seconds since run start."""
    ranges: list[tuple[float, float]] = []
    clean_path = clean_str(file_path)
    if not clean_path or not os.path.isfile(clean_path) or not run_start_str:
        return ranges

    try:
        with open(clean_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "," not in line:
                    continue
                a, b = line.split(",", 1)
                t0 = _seconds_since(run_start_str, _normalize_time_str(a) or a.strip())
                t1 = _seconds_since(run_start_str, _normalize_time_str(b) or b.strip())
                if t0 is None or t1 is None:
                    continue
                if t1 < t0:
                    t0, t1 = t1, t0
                ranges.append((float(t0), float(t1)))
    except Exception:
        return []
    return ranges


def _parse_start_time_from_txt(raw_time: str) -> str:
    """Convert DAQ Start time text to 'YYYY/MM/DD HH:MM:SS' when possible."""
    raw_time = str(raw_time or "").strip()
    if not raw_time:
        return ""

    normalized = _normalize_time_str(raw_time)
    if normalized:
        return normalized

    def build_datetime(year: int, month: int, day: int, time_token: str) -> str:
        time_token = str(time_token or "").split(".", 1)[0]
        parts = [int(x) for x in time_token.split(":")]
        while len(parts) < 3:
            parts.append(0)
        return _format_datetime(datetime(year, month, day, parts[0], parts[1], parts[2]))

    # Chinese DAQ form, e.g. '周日 4月 26 16:47:02 2026'.
    m = re.search(
        r"(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s+"
        r"(?P<time>\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)\s+"
        r"(?P<year>\d{4})",
        raw_time,
    )
    if m:
        year = int(m.group("year"))
        month = int(m.group("month"))
        day = int(m.group("day"))
        time_token = m.group("time")
        try:
            return build_datetime(year, month, day, time_token)
        except ValueError:
            return raw_time

    # Chinese full numeric form, e.g. '2026年4月26日 16:47:02'.
    m = re.search(
        r"(?P<year>\d{4})\s*年\s*(?P<month>\d{1,2})\s*月\s*"
        r"(?P<day>\d{1,2})\s*日?\s+"
        r"(?P<time>\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)",
        raw_time,
    )
    if m:
        year = int(m.group("year"))
        month = int(m.group("month"))
        day = int(m.group("day"))
        time_token = m.group("time")
        try:
            return build_datetime(year, month, day, time_token)
        except ValueError:
            return raw_time

    # Numeric-month ctime-like form from some CoMPASS text files,
    # e.g. '12 27 08:32:19 2025' = 2025/12/27 08:32:19.
    m = re.search(
        r"(?<!\d)(?P<month>\d{1,2})\s+(?P<day>\d{1,2})\s+"
        r"(?P<time>\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)\s+"
        r"(?P<year>\d{4})(?!\d)",
        raw_time,
    )
    if m:
        try:
            return build_datetime(
                int(m.group("year")),
                int(m.group("month")),
                int(m.group("day")),
                m.group("time"),
            )
        except ValueError:
            return raw_time

    for fmt in ("%a %b %d %H:%M:%S %Y", "%b %d %H:%M:%S %Y"):
        try:
            return _format_datetime(datetime.strptime(raw_time, fmt))
        except ValueError:
            pass

    return raw_time


def _metadata_candidates(input_path: str) -> list[str]:
    """Return possible CoMPASS metadata .txt files from one metadata directory."""
    clean = clean_str(input_path)
    if not clean:
        return []
    abs_input = os.path.abspath(clean)
    start_dir = os.path.dirname(abs_input) if os.path.isfile(abs_input) else abs_input
    if os.path.basename(start_dir.rstrip(os.path.sep)).lower() == "raw":
        metadata_dir = os.path.dirname(start_dir.rstrip(os.path.sep))
    else:
        metadata_dir = start_dir
    if not metadata_dir or not os.path.isdir(metadata_dir):
        return []

    out: list[str] = []
    seen: set[str] = set()

    def add(fp: str):
        if fp and fp not in seen and os.path.isfile(fp):
            seen.add(fp)
            out.append(fp)

    run_name = os.path.basename(metadata_dir.rstrip(os.path.sep))
    add(os.path.join(metadata_dir, f"{run_name}_info.txt"))
    add(os.path.join(metadata_dir, f"{run_name}.txt"))

    try:
        txt_files = [
            os.path.join(metadata_dir, fn)
            for fn in os.listdir(metadata_dir)
            if fn.lower().endswith(".txt")
        ]
    except Exception:
        txt_files = []
    txt_files.sort(key=lambda fp: (0 if os.path.basename(fp).lower().endswith("_info.txt") else 1, os.path.basename(fp).lower()))
    for fp in txt_files:
        if fp in seen:
            continue
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                head = f.read(2048)
            if "Start time" in head or re.search(r"CH\d+@", head):
                seen.add(fp)
                out.append(fp)
        except Exception:
            continue
    return out


def _load_run_start_real_time_from_txt(path_str: str) -> tuple[str, dict[int, str]]:
    """Read Start time and per-channel Real time from CoMPASS txt metadata."""
    run_start_str = ""
    ch_real_times: dict[int, str] = {}
    try:
        txt_files = _metadata_candidates(path_str)
        if not txt_files:
            return "", {}
        with open(txt_files[0], "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
        if not lines:
            return "", {}

        for line in lines[:20]:
            if "Start time" in line:
                right = line.split("=", 1)[1].strip() if "=" in line else line.strip()
                run_start_str = _parse_start_time_from_txt(right)
                break

        n_lines = len(lines)
        for idx, line in enumerate(lines):
            m = re.search(r"CH(\d+)@", line)
            if not m:
                continue
            ch = int(m.group(1))
            for sub in lines[idx + 1: min(idx + 15, n_lines)]:
                if "Real time" in sub:
                    rt = sub.split("=", 1)[1].strip() if "=" in sub else sub.strip()
                    rt = _normalize_duration_str(rt)
                    if rt:
                        ch_real_times[ch] = rt
                    break
    except Exception:
        return run_start_str, ch_real_times
    return run_start_str, ch_real_times


def _n42_search_dirs(input_path: str) -> list[str]:
    clean = clean_str(input_path)
    if not clean:
        return []
    abs_input = os.path.abspath(clean)
    if os.path.isfile(abs_input):
        if os.path.basename(abs_input).lower().endswith(".n42"):
            start_dir = os.path.dirname(abs_input)
        else:
            start_dir = os.path.dirname(abs_input)
    else:
        start_dir = abs_input
    if not os.path.isdir(start_dir):
        return []

    out: list[str] = []
    seen: set[str] = set()
    def add_dir(d: str):
        if d and d not in seen and os.path.isdir(d):
            seen.add(d)
            out.append(d)
    if os.path.basename(start_dir.rstrip(os.path.sep)).lower() == "raw":
        add_dir(start_dir)
    else:
        add_dir(os.path.join(start_dir, "raw"))
        add_dir(start_dir)
    return out


def _n42_metadata_files(input_path: str) -> list[str]:
    clean = clean_str(input_path)
    if not clean:
        return []
    abs_input = os.path.abspath(clean)
    if os.path.isfile(abs_input) and os.path.basename(abs_input).lower().endswith(".n42"):
        return [abs_input]
    files: list[str] = []
    seen: set[str] = set()
    for d in _n42_search_dirs(clean):
        try:
            for fn in os.listdir(d):
                if not fn.lower().endswith(".n42"):
                    continue
                fp = os.path.join(d, fn)
                if fp not in seen and os.path.isfile(fp):
                    seen.add(fp)
                    files.append(fp)
        except Exception:
            continue
    return files


def _latest_n42_files_by_channel(files: list[str]) -> list[str]:
    latest: dict[int, tuple[float, str, str]] = {}
    unknown: list[tuple[float, str, str]] = []
    for fp in files or []:
        try:
            mtime = os.path.getmtime(fp)
        except Exception:
            mtime = 0.0
        item = (mtime, os.path.basename(fp), fp)
        ch = _channel_from_filename(fp)
        if ch is None:
            unknown.append(item)
        else:
            old = latest.get(ch)
            if old is None or item[:2] > old[:2]:
                latest[ch] = item
    selected = [item[2] for _, item in sorted(latest.items(), key=lambda kv: kv[0])]
    if not selected and unknown:
        selected = [max(unknown, key=lambda x: (x[0], x[1]))[2]]
    return selected


def _parse_n42_time_metadata(file_path: str) -> tuple[Optional[int], str, str, Optional[float]]:
    ch = _channel_from_filename(file_path)
    try:
        root = ET.parse(file_path).getroot()
        start_elem = _xml_find_first(root, "StartDateTime")
        rt_elem = _xml_find_first(root, "RealTimeDuration")
        start_str = ""
        if start_elem is not None and start_elem.text:
            dt = _parse_run_datetime(start_elem.text.strip())
            if dt is not None:
                start_str = _format_datetime(dt)
        rt_raw = rt_elem.text.strip() if (rt_elem is not None and rt_elem.text) else ""
        rt_seconds = _timestep_str_to_sec(rt_raw) if rt_raw else None
        rt_str = _format_duration_seconds(rt_seconds) if rt_seconds is not None else ""
        return ch, start_str, rt_str, rt_seconds
    except Exception:
        return ch, "", "", None


def _load_run_start_real_time_from_n42(path_str: str) -> tuple[str, dict[int, str]]:
    run_start_candidates: list[datetime] = []
    ch_real_times: dict[int, str] = {}
    fallback_real_times: dict[int, str] = {}
    for i, fp in enumerate(_latest_n42_files_by_channel(_n42_metadata_files(path_str))):
        ch, start_str, rt_str, rt_seconds = _parse_n42_time_metadata(fp)
        dt = _parse_run_datetime(start_str) if start_str else None
        if dt is not None:
            run_start_candidates.append(dt)
        if rt_str and rt_seconds is not None:
            if ch is None:
                fallback_real_times[i] = rt_str
            else:
                ch_real_times[ch] = rt_str
    if not run_start_candidates:
        return "", {}
    run_start = _format_datetime(min(run_start_candidates))
    return run_start, (ch_real_times or fallback_real_times)


def _load_run_start_real_time_from_n42_files(files: list[str]) -> tuple[str, dict[int, str]]:
    """Read Start Time and Real Time from the selected N42 file sequence."""
    run_start_candidates: list[datetime] = []
    ch_real_times: dict[int, str] = {}
    fallback_real_times: dict[int, str] = {}
    for i, fp in enumerate(_latest_n42_files_by_channel(files or [])):
        ch, start_str, rt_str, rt_seconds = _parse_n42_time_metadata(fp)
        dt = _parse_run_datetime(start_str) if start_str else None
        if dt is not None:
            run_start_candidates.append(dt)
        if rt_str and rt_seconds is not None:
            if ch is None:
                fallback_real_times[i] = rt_str
            else:
                ch_real_times[ch] = rt_str
    if not run_start_candidates:
        return "", {}
    return _format_datetime(min(run_start_candidates)), (ch_real_times or fallback_real_times)


def _load_run_start_real_time(path_str: str) -> tuple[str, dict[int, str], str]:
    run_start_str, ch_real_times = _load_run_start_real_time_from_txt(path_str)
    if run_start_str:
        return run_start_str, ch_real_times, "txt"
    run_start_str, ch_real_times = _load_run_start_real_time_from_n42(path_str)
    if run_start_str:
        return run_start_str, ch_real_times, "n42"
    return "", {}, ""


def _max_real_time_str(ch_real_times: dict[int, str], default: str = "01:00:00") -> str:
    best_str = ""
    best_sec = None
    for rt in (ch_real_times or {}).values():
        sec = _timestep_str_to_sec(rt)
        if sec is None:
            continue
        if best_sec is None or sec > best_sec:
            best_sec = sec
            best_str = _format_duration_seconds(sec)
    return best_str or (_normalize_duration_str(default) or default)

def _average_real_time_str(ch_real_times: dict[int, str], default: str = "01:00:00") -> str:
    """Return the arithmetic-mean real time from channel metadata."""
    seconds: list[float] = []
    for rt in (ch_real_times or {}).values():
        sec = _timestep_str_to_sec(rt)
        if sec is not None and np.isfinite(sec):
            seconds.append(float(sec))
    if not seconds:
        return default
    return _format_duration_seconds(float(np.mean(seconds)))


def _read_n42_accumulated_records(datafiles: list[str]) -> list[tuple[float, str, np.ndarray]]:
    """Read accumulated ChannelData arrays and their RealTimeDuration values."""
    records: list[tuple[float, str, np.ndarray]] = []
    for fp in datafiles:
        try:
            root = ET.parse(fp).getroot()
            spectrum = _xml_find_first(root, "Spectrum")
            chan_elem = _xml_find_first(spectrum, "ChannelData") if spectrum is not None else _xml_find_first(root, "ChannelData")
            if chan_elem is None:
                continue
            tokens = "".join(chan_elem.itertext()).split()
            if not tokens:
                continue
            counts = np.asarray([int(tok) for tok in tokens], dtype=np.int64)[:MAX_BINS]
            rt_elem = _xml_find_first(root, "RealTimeDuration")
            rt_seconds = _timestep_str_to_sec(rt_elem.text) if (rt_elem is not None and rt_elem.text) else 0.0
            if rt_seconds is None or not np.isfinite(rt_seconds):
                rt_seconds = 0.0
            records.append((float(rt_seconds), fp, counts))
        except Exception:
            continue
    records.sort(key=lambda item: (item[0], item[1]))
    return records


def _n42_delta_records(records: list[tuple[float, str, np.ndarray]]):
    """Yield non-negative delta spectra with their acquisition intervals."""
    prev_counts: np.ndarray | None = None
    prev_time = 0.0
    for rt_seconds, fp, counts in records:
        if prev_counts is None or counts.size != prev_counts.size:
            delta = counts.copy()
            interval_start = 0.0
        else:
            delta = counts - prev_counts
            interval_start = prev_time
        delta = np.clip(delta, 0, None)
        prev_counts = counts

        interval_end = max(float(rt_seconds), float(interval_start))
        prev_time = interval_end
        yield float(interval_start), float(interval_end), fp, delta, counts.size


def _load_n42_binned_file(datafiles: list[str]) -> N42BinnedSpectrum | None:
    """Load N42 spectra without expanding counts into pseudo-events.

    The returned arrays have one row per non-zero channel increment, not one row
    per count.  Histogramming can then distribute each channel count into the
    requested plotting bins according to the calibrated energy overlap fraction.
    """
    records = _read_n42_accumulated_records(datafiles)
    if not records:
        return None

    all_ch: list[np.ndarray] = []
    all_counts: list[np.ndarray] = []
    all_t0: list[np.ndarray] = []
    all_t1: list[np.ndarray] = []

    for interval_start, interval_end, _fp, delta, n_channels in _n42_delta_records(records):
        if not np.any(delta):
            continue
        nz = np.nonzero(delta > 0)[0]
        if nz.size == 0:
            continue
        all_ch.append(nz.astype(float) + 0.5)
        c = delta[nz].astype(float)
        all_counts.append(c)
        all_t0.append(np.full(nz.size, float(interval_start), dtype=float))
        all_t1.append(np.full(nz.size, float(interval_end), dtype=float))

    if not all_ch:
        return None
    return N42BinnedSpectrum(
        channel_adc=np.concatenate(all_ch),
        counts=np.concatenate(all_counts),
        interval_start=np.concatenate(all_t0),
        interval_end=np.concatenate(all_t1),
    )


def _load_n42_file(datafiles: list[str]) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Load N42 spectra as pseudo-events with relative timestamps.

    Each N42 file stores an accumulated spectrum and a RealTimeDuration.  Consecutive
    files from the same channel are treated as cumulative snapshots; the increment in
    counts is assigned uniformly over the interval from the previous snapshot time to
    the current snapshot time.  With a single N42 file, events are assigned over
    [0, RealTimeDuration].  The resulting timestamp array is therefore in seconds
    relative to Start Time, matching the ROOT Timestamp convention used by this UI.
    """
    records: list[tuple[float, str, np.ndarray]] = []
    for fp in datafiles:
        try:
            root = ET.parse(fp).getroot()
            spectrum = _xml_find_first(root, "Spectrum")
            chan_elem = _xml_find_first(spectrum, "ChannelData") if spectrum is not None else _xml_find_first(root, "ChannelData")
            if chan_elem is None:
                continue
            tokens = "".join(chan_elem.itertext()).split()
            if not tokens:
                continue
            counts = np.asarray([int(tok) for tok in tokens], dtype=np.int64)[:MAX_BINS]
            rt_elem = _xml_find_first(root, "RealTimeDuration")
            rt_seconds = _timestep_str_to_sec(rt_elem.text) if (rt_elem is not None and rt_elem.text) else 0.0
            if rt_seconds is None or not np.isfinite(rt_seconds):
                rt_seconds = 0.0
            records.append((float(rt_seconds), fp, counts))
        except Exception:
            continue

    if not records:
        return None, None

    records.sort(key=lambda item: (item[0], item[1]))
    all_E: list[np.ndarray] = []
    all_ts: list[np.ndarray] = []
    prev_counts: np.ndarray | None = None
    prev_time = 0.0

    for rt_seconds, _fp, counts in records:
        if prev_counts is None or counts.size != prev_counts.size:
            delta = counts.copy()
            interval_start = 0.0
        else:
            delta = counts - prev_counts
            interval_start = prev_time
        delta = np.clip(delta, 0, None)
        prev_counts = counts

        interval_end = max(float(rt_seconds), float(interval_start))
        prev_time = interval_end

        if not np.any(delta):
            continue

        channels = np.arange(counts.size, dtype=np.int64) + 0.5
        energy_events = np.repeat(channels, delta)
        n_events = energy_events.size
        if n_events == 1:
            ts_events = np.asarray([interval_end], dtype=float)
        elif interval_end > interval_start:
            ts_events = np.linspace(interval_start, interval_end, n_events, endpoint=True, dtype=float)
        else:
            ts_events = np.full(n_events, interval_end, dtype=float)
        all_E.append(energy_events)
        all_ts.append(ts_events)

    if not all_E:
        return None, None
    return np.concatenate(all_E), np.concatenate(all_ts)



