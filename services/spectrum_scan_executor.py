from __future__ import annotations

import threading
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from typing import Any, Callable

import numpy as np

from .spectrum_scan import (
    _init_fit_scan_worker,
    _run_fit_scan_worker,
    _score_fit_scan_row,
    _score_target_fit,
)


def run_fit_scan_pairs(
    *,
    E: np.ndarray,
    S: np.ndarray,
    pairs: list[tuple[float, float]],
    scan_config: dict[str, Any],
    actual_threads: int,
    cancel_event: threading.Event | None,
    progress_reporter: Callable[[dict[str, Any], bool], None] | None,
) -> dict[str, Any]:
    successful: list[dict[str, Any]] = []
    failed_count = 0
    first_fit_error = ""
    completed_count = 0
    target_met_so_far = 0
    accepted_so_far = 0
    best_target_so_far: dict[str, Any] | None = None
    cancelled = False

    def update_best_target(row: dict[str, Any]) -> None:
        nonlocal best_target_so_far, target_met_so_far, accepted_so_far
        if row.get("accepted_ok"):
            accepted_so_far += 1
        if not row.get("target_ok"):
            return
        target_met_so_far += 1
        if best_target_so_far is None or _score_target_fit(row) < _score_target_fit(best_target_so_far):
            best_target_so_far = row

    last_progress_emit_time = 0.0
    last_progress_completed = -1
    progress_min_interval_s = 0.35
    progress_min_completed_step = max(1, min(20, actual_threads))

    def emit_progress(force: bool = False) -> None:
        nonlocal last_progress_emit_time, last_progress_completed
        if progress_reporter is None:
            return
        now = time.monotonic()
        is_done_edge = completed_count <= 0 or completed_count >= len(pairs)
        is_cancel_edge = bool(cancel_event.is_set()) if cancel_event is not None else False
        completed_delta = completed_count - last_progress_completed
        if not force and not is_done_edge and not is_cancel_edge:
            if completed_delta < progress_min_completed_step and (now - last_progress_emit_time) < progress_min_interval_s:
                return
        progress_reporter({
            "scan_total": int(len(pairs)),
            "scan_completed": int(completed_count),
            "scan_success": int(len(successful)),
            "scan_failed": int(failed_count),
            "scan_target_met": int(target_met_so_far),
            "scan_accepted": int(accepted_so_far),
            "scan_best_target_row": best_target_so_far,
            "scan_threads": int(actual_threads),
            "scan_first_fit_error": first_fit_error,
            "cancel_requested": bool(cancel_event.is_set()) if cancel_event is not None else False,
        }, force)
        last_progress_emit_time = now
        last_progress_completed = completed_count

    emit_progress(force=True)
    if actual_threads <= 1:
        _init_fit_scan_worker(E, S, scan_config)
        for pair in pairs:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            try:
                row = _run_fit_scan_worker(pair)
                successful.append(row)
                update_best_target(row)
            except Exception as exc:
                failed_count += 1
                if not first_fit_error:
                    first_fit_error = repr(exc)
            completed_count += 1
            emit_progress()
    else:
        executor = ProcessPoolExecutor(
            max_workers=actual_threads,
            initializer=_init_fit_scan_worker,
            initargs=(E, S, scan_config),
        )
        pending: set[Any] = set()
        pair_index = 0

        def submit_next() -> bool:
            nonlocal pair_index
            if cancel_event is not None and cancel_event.is_set():
                return False
            if pair_index >= len(pairs):
                return False
            pending.add(executor.submit(_run_fit_scan_worker, pairs[pair_index]))
            pair_index += 1
            return True

        try:
            max_pending = max(actual_threads, min(len(pairs), actual_threads * 2))
            for _ in range(max_pending):
                submit_next()
            while pending:
                done, pending = wait(pending, timeout=0.20, return_when=FIRST_COMPLETED)
                if not done:
                    if cancel_event is not None and cancel_event.is_set():
                        cancelled = True
                        for future in pending:
                            future.cancel()
                        break
                    continue
                for future in done:
                    try:
                        row = future.result()
                        successful.append(row)
                        update_best_target(row)
                    except Exception as exc:
                        failed_count += 1
                        if not first_fit_error:
                            first_fit_error = repr(exc)
                    completed_count += 1
                    emit_progress()
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    for future in pending:
                        future.cancel()
                    break
                while len(pending) < max_pending and submit_next():
                    pass
        finally:
            executor.shutdown(wait=True, cancel_futures=True)

    emit_progress(force=True)
    if cancel_event is not None and cancel_event.is_set():
        cancelled = True

    return {
        "successful": successful,
        "failed_count": int(failed_count),
        "first_fit_error": first_fit_error,
        "completed_count": int(completed_count),
        "target_met_so_far": int(target_met_so_far),
        "accepted_so_far": int(accepted_so_far),
        "best_target_so_far": best_target_so_far,
        "cancelled": bool(cancelled),
    }


def sort_fit_scan_successes(successful: list[dict[str, Any]], target_rb: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], bool]:
    target_met = [row for row in successful if row.get("target_ok")]
    target_reached = bool(target_met)
    accepted = [row for row in successful if row.get("accepted_ok")]
    if target_reached:
        successful.sort(key=lambda row: _score_fit_scan_row(row, target_rb))
    else:
        def miss_score(row: dict[str, Any]) -> tuple[float, float, float, float]:
            rb = float(row.get("e_incident_rb_primary", float("nan")))
            nrmse = float(row.get("nrmse", float("nan")))
            chi2 = float(row.get("reduced_chi2_poisson", float("nan")))
            width = float(row.get("width", 0.0))
            return (
                rb if np.isfinite(rb) else 1e9,
                nrmse if np.isfinite(nrmse) else 1e9,
                chi2 if np.isfinite(chi2) else 1e9,
                -width,
            )
        successful.sort(key=miss_score)
    return successful, target_met, accepted, target_reached
