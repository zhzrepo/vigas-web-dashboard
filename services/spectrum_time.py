from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np

from .common import clean_str


DISPLAY_DATETIME_FMT = "%Y/%m/%d %H:%M:%S"
DISPLAY_DURATION_RE = re.compile(r"^\s*(\d+):(\d{1,2})(?::(\d{1,2}(?:\.\d*)?))?\s*$")


def _parse_run_datetime(value: Any) -> Optional[datetime]:
    """Parse an absolute run time into a naive datetime with integer-second precision."""
    s = str(value or "").strip()
    if not s:
        return None

    s = s.replace("／", "/")
    if "T" in s or "t" in s:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00")).replace(tzinfo=None, microsecond=0)
        except ValueError:
            pass

    # Drop a trailing timezone offset for display/selection purposes.  The DAQ timestamps
    # used below are relative to Start Time, so only a consistent absolute origin is needed.
    s_no_tz = re.sub(r"\s*([+-]\d{2}:?\d{2})$", "", s).strip()
    for fmt in (
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%dT%H:%M:%S",
        "%Y/%m/%dT%H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%m %d %H:%M:%S %Y",
        "%m %d %H:%M %Y",
        "%m/%d %H:%M:%S %Y",
        "%m/%d %H:%M %Y",
    ):
        try:
            return datetime.strptime(s_no_tz, fmt).replace(microsecond=0)
        except ValueError:
            continue

    # CoMPASS metadata may use a ctime-like numeric-month form without a
    # weekday, for example: '12 27 08:32:19 2025'.
    m = re.search(
        r"(?<!\d)(?P<month>\d{1,2})\s+(?P<day>\d{1,2})\s+"
        r"(?P<time>\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)\s+"
        r"(?P<year>\d{4})(?!\d)",
        s_no_tz,
    )
    if m:
        try:
            parts = [int(x) for x in m.group("time").split(":")]
            while len(parts) < 3:
                parts.append(0)
            return datetime(
                int(m.group("year")),
                int(m.group("month")),
                int(m.group("day")),
                parts[0],
                parts[1],
                parts[2],
            ).replace(microsecond=0)
        except ValueError:
            pass

    return None


def _format_datetime(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    return dt.replace(microsecond=0).strftime(DISPLAY_DATETIME_FMT)


def _normalize_time_str(raw: Any) -> str:
    """Normalize an absolute time string to 'YYYY/MM/DD HH:MM:SS'."""
    s = clean_str(raw)
    if not s:
        return ""

    dt = _parse_run_datetime(s)
    if dt is not None:
        return _format_datetime(dt)

    # Last-resort parser for compact numeric forms such as YYYYMMDDHHMMSS.
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) < 8:
        return ""
    try:
        y = int(digits[0:4])
        mo = int(digits[4:6])
        d = int(digits[6:8])
        hh = int(digits[8:10]) if len(digits) >= 10 else 0
        mi = int(digits[10:12]) if len(digits) >= 12 else 0
        ss = int(digits[12:14]) if len(digits) >= 14 else 0
        return _format_datetime(datetime(y, mo, d, hh, mi, ss))
    except Exception:
        return ""


def _seconds_since(ref_time_str: str, time_str: str) -> Optional[float]:
    """Convert an absolute time to seconds relative to the absolute run start."""
    try:
        t_ref = _parse_run_datetime(ref_time_str)
        t_val = _parse_run_datetime(time_str)
        if not (t_ref and t_val):
            return None
        return float(round((t_val - t_ref).total_seconds()))
    except Exception:
        return None


def _time_str_since(ref_time_str: str, seconds: float) -> Optional[str]:
    """Convert seconds relative to Start Time back to an absolute display time."""
    try:
        t_ref = _parse_run_datetime(ref_time_str)
        if t_ref is None:
            return None
        return _format_datetime(t_ref + timedelta(seconds=int(round(float(seconds)))))
    except Exception:
        return None


def _timestep_str_to_sec(time_str: Any) -> Optional[float]:
    """Parse HH:MM:SS, HH:MM, ISO-8601 PT..., or a plain seconds value."""
    s = str(time_str or "").strip()
    if not s:
        return None

    s_up = s.upper()
    if s_up.startswith("PT"):
        body = s_up[2:]
        h_match = re.search(r"(\d+(?:\.\d*)?)H", body)
        m_match = re.search(r"(\d+(?:\.\d*)?)M", body)
        s_match = re.search(r"(\d+(?:\.\d*)?)S", body)
        hours = float(h_match.group(1)) if h_match else 0.0
        minutes = float(m_match.group(1)) if m_match else 0.0
        seconds = float(s_match.group(1)) if s_match else 0.0
        return hours * 3600.0 + minutes * 60.0 + seconds

    m = DISPLAY_DURATION_RE.match(s)
    if m:
        hours = int(m.group(1))
        minutes = int(m.group(2))
        seconds = float(m.group(3) or 0.0)
        return hours * 3600.0 + minutes * 60.0 + seconds

    try:
        value = float(s)
        if np.isfinite(value):
            return value
    except Exception:
        pass
    return None


def _format_duration_seconds(seconds: float) -> str:
    """Format seconds as HH:MM:SS with integer-second precision."""
    try:
        total = float(seconds)
    except Exception:
        return ""
    if not np.isfinite(total) or total < 0:
        return ""
    total_int = int(round(total))
    hours = total_int // 3600
    rem = total_int - hours * 3600
    minutes = rem // 60
    sec = rem - minutes * 60
    return f"{hours:02d}:{minutes:02d}:{sec:02d}"


def _normalize_duration_str(value: Any) -> str:
    seconds = _timestep_str_to_sec(value)
    return _format_duration_seconds(seconds) if seconds is not None else ""


