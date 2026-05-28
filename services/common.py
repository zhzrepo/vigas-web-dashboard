from __future__ import annotations

from collections import deque
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Iterable

import numpy as np


class MessageBuffer:
    """Small thread-safe log buffer used by long-running services."""

    def __init__(self, maxlen: int = 80):
        self._items: deque[str] = deque(maxlen=maxlen)
        self._lock = Lock()

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def push(self, text: str, with_time: bool = True) -> None:
        text = clean_str(text)
        if not text:
            return
        if with_time:
            text = f"[{datetime.now().strftime('%H:%M:%S')}] {text}"
        with self._lock:
            self._items.append(text)

    def text(self) -> str:
        with self._lock:
            return "\n".join(self._items)

    def list(self) -> list[str]:
        with self._lock:
            return list(self._items)


def clean_str(x: Any, default: str = "") -> str:
    """Normalize EPICS/HTML/JSON string-like values to a clean Python string."""
    if x is None:
        return default
    if isinstance(x, (bytes, bytearray, np.bytes_)):
        s = x.decode("utf-8", errors="ignore")
    elif isinstance(x, (list, tuple, np.ndarray)) and all(isinstance(i, (int, np.integer)) for i in x):
        s = bytes(x).decode("utf-8", errors="ignore")
    else:
        s = str(x)
    s = s.split("\x00", 1)[0].strip()
    return s if s else default


def as_float(data: dict[str, Any], key: str, default: float) -> float:
    """Parse a finite float from a JSON/query-like mapping, falling back on failure."""
    try:
        value = float(data.get(key, default))
    except Exception:
        return float(default)
    return value if np.isfinite(value) else float(default)


def as_int(data: dict[str, Any], key: str, default: int) -> int:
    """Parse an integer from a JSON/query-like mapping, falling back on failure."""
    try:
        value = float(data.get(key, default))
        if not np.isfinite(value):
            return int(default)
        return int(value)
    except Exception:
        return int(default)


def finite_float_list(values: Iterable[float]) -> list[float | None]:
    """Return a JSON-friendly list; NaN/Inf are converted to None."""
    out: list[float | None] = []
    for v in values:
        try:
            f = float(v)
        except Exception:
            out.append(None)
            continue
        out.append(f if np.isfinite(f) else None)
    return out


def finite_nested(values: np.ndarray) -> list[list[float | None]]:
    arr = np.asarray(values)
    if arr.ndim != 2:
        raise ValueError("finite_nested expects a 2D array")
    return [finite_float_list(row) for row in arr]


def json_safe(value: Any) -> Any:
    """Recursively convert NumPy/Python non-finite values to strict JSON values.

    Browsers reject JSON containing bare NaN/Infinity tokens.  Flask/Python can
    emit those tokens by default, so API responses should pass through this
    helper before jsonify/json.dump when fitted quantities may be undefined.
    """
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        f = float(value)
        return f if np.isfinite(f) else None
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(v) for v in value]
    if isinstance(value, np.ndarray):
        return json_safe(value.tolist())
    try:
        f = float(value)
    except Exception:
        return value
    return f if np.isfinite(f) else None


def safe_relative_path(name: str, default: str = "output.bin") -> Path:
    """Reject absolute or parent-traversal paths for files inside a build dir."""
    clean = clean_str(name, default)
    p = Path(clean)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError("Output must be a relative path inside the build directory.")
    return p
