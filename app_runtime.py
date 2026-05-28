from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from threading import Lock, Timer

from flask import request

from services.icsim_service import ICSimService
from services.spectrum_service import SpectrumService
from services.flux_service import FluxService

BASE_DIR = Path(__file__).resolve().parent
CACHE_ROOT = Path(os.getenv("VIGAS_CACHE_DIR", str(BASE_DIR / "cache")))
CACHE_ROOT.mkdir(parents=True, exist_ok=True)

# Cache cleanup settings. They can be overridden from the environment, for example:
#   VIGAS_CACHE_TTL_SECONDS=86400 python app.py
CACHE_TTL_SECONDS = int(os.getenv("VIGAS_CACHE_TTL_SECONDS", str(24 * 60 * 60)))
CACHE_CLOSED_GRACE_SECONDS = int(os.getenv("VIGAS_CACHE_CLOSED_GRACE_SECONDS", "15"))
CACHE_CLEANUP_INTERVAL_SECONDS = int(os.getenv("VIGAS_CACHE_CLEANUP_INTERVAL_SECONDS", "3600"))
CACHE_TOUCH_INTERVAL_SECONDS = int(os.getenv("VIGAS_CACHE_TOUCH_INTERVAL_SECONDS", str(10 * 60)))
CACHE_META_FILENAME = ".vigas_session_meta.json"
CACHE_CLOSING_FILENAME = ".vigas_session_closing.json"

# One browser window = one frontend session.
_icsim_sessions: dict[str, ICSimService] = {}
_spectrum_sessions: dict[str, SpectrumService] = {}
_flux_sessions: dict[str, FluxService] = {}
_session_lock = Lock()
_cleanup_lock = Lock()
_cache_touch_lock = Lock()
_last_cache_cleanup = 0.0
_last_cache_touch_by_session: dict[str, float] = {}


def sanitize_session_id(raw: str | None) -> str:
    raw = (raw or "default").strip()
    safe = "".join(ch for ch in raw if ch.isalnum() or ch in "-_")
    return (safe[:128] or "default")


def get_session_id() -> str:
    return sanitize_session_id(request.headers.get("X-VIGAS-Session-ID"))


def safe_cache_key(raw: str) -> str:
    raw = (raw or "cache").strip()
    safe = "".join(ch for ch in raw if ch.isalnum() or ch in "-_.")
    return (safe[:160] or "cache")


def cache_dir_for_session(session_id: str, create: bool = True) -> Path:
    path = CACHE_ROOT / sanitize_session_id(session_id)
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir_for_current_session() -> Path:
    session_id = get_session_id()
    touch_cache_session(session_id)
    return cache_dir_for_session(session_id)


def cache_file_for_current_session(cache_key: str) -> Path:
    return cache_dir_for_current_session() / f"{safe_cache_key(cache_key)}.json"


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(path)


def read_json(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def remove_backend_session_services(session_id: str) -> None:
    session_id = sanitize_session_id(session_id)
    with _session_lock:
        _icsim_sessions.pop(session_id, None)
        _spectrum_sessions.pop(session_id, None)
        _flux_sessions.pop(session_id, None)


def delete_cache_session(session_id: str) -> None:
    session_id = sanitize_session_id(session_id)
    path = cache_dir_for_session(session_id, create=False)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    with _cache_touch_lock:
        _last_cache_touch_by_session.pop(session_id, None)
    remove_backend_session_services(session_id)


def touch_cache_session(session_id: str | None = None) -> None:
    session_id = sanitize_session_id(session_id)
    now = time.time()
    path = cache_dir_for_session(session_id)
    meta_path = path / CACHE_META_FILENAME
    closing_path = path / CACHE_CLOSING_FILENAME

    # A close marker must be canceled immediately. The metadata write itself is
    # throttled for normal API polling to avoid rewriting last_accessed on every
    # status request.
    force_write = False
    try:
        if closing_path.exists():
            closing_path.unlink()
            force_write = True
    except Exception:
        force_write = True

    with _cache_touch_lock:
        last_touch = _last_cache_touch_by_session.get(session_id, 0.0)
        touch_interval = max(0, CACHE_TOUCH_INTERVAL_SECONDS)
        if (
            not force_write
            and touch_interval > 0
            and meta_path.exists()
            and now - last_touch < touch_interval
        ):
            return
        _last_cache_touch_by_session[session_id] = now

    meta = read_json(meta_path)
    created_at = float(meta.get("created_at", now) or now)
    meta.update({
        "session_id": session_id,
        "created_at": created_at,
        "last_accessed": now,
        "ttl_seconds": CACHE_TTL_SECONDS,
        "touch_interval_seconds": CACHE_TOUCH_INTERVAL_SECONDS,
    })
    try:
        write_json_atomic(meta_path, meta)
    except Exception:
        pass


def last_accessed_for_cache_dir(path: Path) -> float:
    meta = read_json(path / CACHE_META_FILENAME)
    try:
        return float(meta.get("last_accessed", path.stat().st_mtime))
    except Exception:
        return path.stat().st_mtime


def delete_closed_session_if_still_closed(session_id: str, closed_at: float) -> None:
    session_id = sanitize_session_id(session_id)
    path = cache_dir_for_session(session_id, create=False)
    closing_path = path / CACHE_CLOSING_FILENAME
    closing = read_json(closing_path)
    try:
        marker_closed_at = float(closing.get("closed_at", 0.0))
    except Exception:
        marker_closed_at = 0.0

    if path.exists() and closing_path.exists() and abs(marker_closed_at - closed_at) < 1e-6:
        delete_cache_session(session_id)


def schedule_closed_session_cleanup(session_id: str, closed_at: float) -> None:
    timer = Timer(
        max(0, CACHE_CLOSED_GRACE_SECONDS),
        delete_closed_session_if_still_closed,
        args=(sanitize_session_id(session_id), closed_at),
    )
    timer.daemon = True
    timer.start()


def cleanup_expired_cache_dirs(force: bool = False) -> None:
    global _last_cache_cleanup
    now = time.time()
    if not force and now - _last_cache_cleanup < CACHE_CLEANUP_INTERVAL_SECONDS:
        return

    with _cleanup_lock:
        now = time.time()
        if not force and now - _last_cache_cleanup < CACHE_CLEANUP_INTERVAL_SECONDS:
            return
        _last_cache_cleanup = now

        if not CACHE_ROOT.exists():
            return

        for session_dir in CACHE_ROOT.iterdir():
            if not session_dir.is_dir():
                continue

            session_id = session_dir.name
            should_delete = False

            closing = read_json(session_dir / CACHE_CLOSING_FILENAME)
            try:
                closed_at = float(closing.get("closed_at", 0.0))
            except Exception:
                closed_at = 0.0

            if closed_at and now - closed_at >= CACHE_CLOSED_GRACE_SECONDS:
                should_delete = True
            elif CACHE_TTL_SECONDS > 0 and now - last_accessed_for_cache_dir(session_dir) >= CACHE_TTL_SECONDS:
                should_delete = True

            if should_delete:
                delete_cache_session(session_id)


def get_icsim_service() -> ICSimService:
    session_id = get_session_id()
    with _session_lock:
        if session_id not in _icsim_sessions:
            _icsim_sessions[session_id] = ICSimService()
        return _icsim_sessions[session_id]


def get_spectrum_service() -> SpectrumService:
    session_id = get_session_id()
    with _session_lock:
        if session_id not in _spectrum_sessions:
            _spectrum_sessions[session_id] = SpectrumService()
        return _spectrum_sessions[session_id]


def get_flux_service() -> FluxService:
    session_id = get_session_id()
    with _session_lock:
        if session_id not in _flux_sessions:
            _flux_sessions[session_id] = FluxService()
        return _flux_sessions[session_id]


def cache_maintenance_before_request() -> None:
    cleanup_expired_cache_dirs()
    # Do not cancel the close marker while processing the close notification.
    if request.path == "/api/cache/close-session":
        return
    # Only API requests carry the per-window session header reliably.
    if request.path.startswith("/api/"):
        touch_cache_session(get_session_id())
