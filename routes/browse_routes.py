from __future__ import annotations

import os

from flask import Blueprint, jsonify, request

bp = Blueprint("browse", __name__)

_BROWSE_LAST_PATHS: dict[str, str] = {}


def _existing_initial_dir(path: str) -> str:
    """Return the nearest existing directory for a dialog initialdir."""
    path = (path or "").strip().strip('"')
    if not path:
        return ""

    candidate = os.path.abspath(os.path.expanduser(path))
    if os.path.isfile(candidate):
        candidate = os.path.dirname(candidate)

    while candidate and not os.path.isdir(candidate):
        parent = os.path.dirname(candidate)
        if parent == candidate:
            return ""
        candidate = parent
    return candidate if os.path.isdir(candidate) else ""


def _file_initial_options(path: str) -> dict[str, str]:
    """Build initialdir/initialfile options for askopenfilename."""
    path = (path or "").strip().strip('"')
    if not path:
        return {}

    expanded = os.path.abspath(os.path.expanduser(path))
    if os.path.isdir(expanded):
        return {"initialdir": expanded}

    initialdir = _existing_initial_dir(os.path.dirname(expanded))
    options: dict[str, str] = {}
    if initialdir:
        options["initialdir"] = initialdir
    initialfile = os.path.basename(expanded)
    if initialfile:
        options["initialfile"] = initialfile
    return options


def _browse_path_dialog(kind: str, current_path: str = "", scope: str = "") -> tuple[bool, str, str]:
    kind = (kind or "").strip().lower()
    if kind not in {"directory", "file"}:
        return False, "", "Invalid browse kind."

    scope = (scope or "").strip().lower()
    if scope and not current_path:
        current_path = _BROWSE_LAST_PATHS.get(scope, "")

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        if kind == "directory":
            options = {"title": "Select data directory"}
            initialdir = _existing_initial_dir(current_path)
            if initialdir:
                options["initialdir"] = initialdir
            selected = filedialog.askdirectory(**options)
        else:
            options = {"title": "Select time-exclusion file"}
            options.update(_file_initial_options(current_path))
            selected = filedialog.askopenfilename(**options)
        root.destroy()

        if selected:
            if scope:
                _BROWSE_LAST_PATHS[scope] = selected
            return True, selected, "Path selected."
        return False, "", "Browse canceled."
    except Exception as exc:
        return False, "", (
            "Native browse dialog is unavailable. "
            "This works only when the Flask process can open a desktop GUI. "
            f"Details: {exc}"
        )


@bp.post("/api/browse/path")
def api_browse_path():
    data = request.get_json(silent=True) or {}
    ok, selected, message = _browse_path_dialog(
        str(data.get("kind", "")),
        str(data.get("current_path", "")),
        str(data.get("scope", "")),
    )
    return jsonify({"ok": ok, "path": selected, "message": message})
