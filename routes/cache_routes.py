from __future__ import annotations

import json
import time

from flask import Blueprint, jsonify, request

from app_runtime import (
    CACHE_CLOSED_GRACE_SECONDS,
    CACHE_CLOSING_FILENAME,
    cache_file_for_current_session,
    cache_dir_for_session,
    cleanup_expired_cache_dirs,
    delete_cache_session,
    get_session_id,
    safe_cache_key,
    sanitize_session_id,
    schedule_closed_session_cleanup,
    write_json_atomic,
)

bp = Blueprint("cache", __name__, url_prefix="/api/cache")


@bp.get("/<cache_key>")
def api_cache_get(cache_key: str):
    path = cache_file_for_current_session(cache_key)
    if not path.exists():
        return jsonify({"ok": True, "value": None, "message": "Cache miss."})
    try:
        with path.open("r", encoding="utf-8") as f:
            payload = json.load(f)
        return jsonify({"ok": True, "value": payload.get("value"), "saved_at": payload.get("saved_at")})
    except Exception as exc:
        return jsonify({"ok": False, "value": None, "message": f"Failed to read cache: {exc}"})


@bp.post("/<cache_key>")
def api_cache_set(cache_key: str):
    data = request.get_json(silent=True) or {}
    path = cache_file_for_current_session(cache_key)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        payload = {
            "session_id": get_session_id(),
            "key": safe_cache_key(cache_key),
            "saved_at": time.time(),
            "value": data.get("value"),
        }
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        tmp.replace(path)
        return jsonify({"ok": True, "message": "Cache saved."})
    except Exception as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass
        return jsonify({"ok": False, "message": f"Failed to save cache: {exc}"})


@bp.delete("/current")
def api_cache_clear_current():
    try:
        delete_cache_session(get_session_id())
        return jsonify({"ok": True, "message": "Current session cache cleared."})
    except Exception as exc:
        return jsonify({"ok": False, "message": f"Failed to clear cache: {exc}"})


@bp.post("/close-session")
def api_cache_close_session():
    data = request.get_json(silent=True) or {}
    session_id = sanitize_session_id(data.get("session_id") or request.headers.get("X-VIGAS-Session-ID"))
    closed_at = time.time()
    path = cache_dir_for_session(session_id)
    try:
        write_json_atomic(path / CACHE_CLOSING_FILENAME, {
            "session_id": session_id,
            "closed_at": closed_at,
            "grace_seconds": CACHE_CLOSED_GRACE_SECONDS,
        })
        schedule_closed_session_cleanup(session_id, closed_at)
        return jsonify({"ok": True, "message": "Session cache marked for cleanup."})
    except Exception as exc:
        return jsonify({"ok": False, "message": f"Failed to mark session closed: {exc}"})


@bp.post("/cleanup")
def api_cache_cleanup():
    cleanup_expired_cache_dirs(force=True)
    return jsonify({"ok": True, "message": "Expired cache cleanup completed."})
