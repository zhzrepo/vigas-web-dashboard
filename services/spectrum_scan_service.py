from __future__ import annotations

import threading
import time
from typing import Any

import numpy as np

from .common import finite_float_list
from .spectrum_scan import _write_target_met_scan_csv
from .spectrum_scan_config import prepare_fit_scan_context_arrays
from .spectrum_scan_executor import run_fit_scan_pairs, sort_fit_scan_successes
from .spectrum_scan_payload import make_fit_scan_curve_payload


class SpectrumFitScanMixin:
    """Fit-range scan methods mixed into SpectrumService.

    The mixin keeps the long-running scan/progress/process-pool logic separate
    from normal spectrum loading and single-peak fitting.  It assumes the host
    service provides _lock, _enter_running(), _set_state(), messages, axis_unit,
    panel_name, no_data_message, _e_axis, _spec, _last_fit_mean, and
    _last_fit_rms.
    """

    def fit_range_scan_start(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Start a fit-range scan in a background thread."""
        with self._fit_scan_lock:
            active_job = self._fit_scan_job if self._fit_scan_job and self._fit_scan_job.get("active") else None
        if active_job is not None:
            status = self.fit_range_scan_status()
            status.update({"ok": False, "state": "RUNNING", "message": "Fit range scan is already running."})
            return status

        if not self._enter_running():
            return {"ok": False, "state": "RUNNING", "message": f"{self.panel_name} is already running."}

        job_id = int(time.time() * 1000)
        cancel_event = threading.Event()
        job = {
            "job_id": job_id,
            "active": True,
            "done": False,
            "cancel_requested": False,
            "state": "RUNNING",
            "message": "Fit range scan started.",
            "scan_total": 0,
            "scan_completed": 0,
            "scan_success": 0,
            "scan_failed": 0,
            "scan_first_fit_error": "",
            "scan_target_met": 0,
            "scan_accepted": 0,
            "scan_best_target_fit": None,
            "scan_threads": 1,
            "result": None,
        }
        with self._fit_scan_lock:
            self._fit_scan_job = job
            self._fit_scan_cancel_event = cancel_event

        thread = threading.Thread(
            target=self._fit_range_scan_worker,
            args=(job_id, dict(raw), cancel_event),
            daemon=True,
        )
        with self._fit_scan_lock:
            self._fit_scan_thread = thread
        thread.start()
        return self.fit_range_scan_status()

    def fit_range_scan_cancel(self) -> dict[str, Any]:
        """Request early termination of the current fit-range scan."""
        with self._fit_scan_lock:
            job = self._fit_scan_job
            cancel_event = self._fit_scan_cancel_event
            if not job or not job.get("active"):
                return {"ok": True, "active": False, "state": self._state, "message": "No fit range scan is running."}
            job["cancel_requested"] = True
            job["message"] = "Stop requested. Waiting for the current scan tasks to finish/cancel..."
            if cancel_event is not None:
                cancel_event.set()
        return self.fit_range_scan_status()

    def fit_range_scan_status(self) -> dict[str, Any]:
        """Return the latest async fit-range scan status/result."""
        with self._fit_scan_lock:
            if not self._fit_scan_job:
                return {"ok": True, "active": False, "done": False, "state": self._state, "message": "No fit range scan has been started."}
            job = dict(self._fit_scan_job)
        return {"ok": True, **job}

    def _fit_range_scan_worker(self, job_id: int, raw: dict[str, Any], cancel_event: threading.Event) -> None:
        def progress_cb(**kwargs: Any) -> None:
            with self._fit_scan_lock:
                job = self._fit_scan_job
                if not job or job.get("job_id") != job_id:
                    return
                job.update(kwargs)
                total = int(job.get("scan_total") or 0)
                completed = int(job.get("scan_completed") or 0)
                success = int(job.get("scan_success") or 0)
                failed = int(job.get("scan_failed") or 0)
                target_met = int(job.get("scan_target_met") or 0)
                accepted = int(job.get("scan_accepted") or 0)
                job["message"] = (
                    f"Fit range scan running... scan: {completed}/{total}; "
                    f"success={success}, failed={failed}, target-met={target_met}, accepted={accepted}"
                )

        try:
            result = self._fit_range_scan_core(raw, cancel_event=cancel_event, progress_cb=progress_cb)
            final_state = result.get("state") or ("DONE" if result.get("ok") else "ERROR")
        except Exception as exc:
            result = {"ok": False, "state": "ERROR", "message": repr(exc)}
            final_state = "ERROR"
            self.messages.push(f"Fit range scan failed: {exc!r}")

        with self._fit_scan_lock:
            job = self._fit_scan_job
            if job and job.get("job_id") == job_id:
                job.update({
                    "active": False,
                    "done": True,
                    "state": final_state,
                    "result": result,
                    "message": result.get("message", "Fit range scan completed."),
                    "scan_total": result.get("scan_total", job.get("scan_total", 0)),
                    "scan_completed": result.get("scan_completed", job.get("scan_completed", 0)),
                    "scan_success": result.get("scan_success", job.get("scan_success", 0)),
                    "scan_failed": result.get("scan_failed", job.get("scan_failed", 0)),
                    "scan_first_fit_error": result.get("scan_first_fit_error", job.get("scan_first_fit_error", "")),
                    "scan_target_met": result.get("scan_target_met", job.get("scan_target_met", 0)),
                    "scan_accepted": result.get("scan_accepted", job.get("scan_accepted", 0)),
                    "scan_best_target_fit": result.get("scan_best_target_fit", job.get("scan_best_target_fit")),
                    "scan_threads": result.get("scan_threads", job.get("scan_threads", 1)),
                    "cancel_requested": bool(result.get("scan_cancelled", job.get("cancel_requested", False))),
                })
        self._set_state(final_state)

    def fit_range_scan(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Synchronous fit range scan kept for compatibility."""
        if not self._enter_running():
            return {"ok": False, "state": "RUNNING", "message": f"{self.panel_name} is already running."}
        try:
            result = self._fit_range_scan_core(raw)
            self._set_state(result.get("state") or ("DONE" if result.get("ok") else "ERROR"))
            return result
        except Exception as exc:
            self._set_state("ERROR")
            self.messages.push(f"Fit range scan failed: {exc!r}")
            return {"ok": False, "state": "ERROR", "message": repr(exc)}

    def _prepare_fit_scan_context(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Copy the current data arrays and delegate scan-config parsing."""
        with self._lock:
            E = None if self._e_axis is None else self._e_axis.copy()
            S = None if self._spec is None else self._spec.copy()
        if E is None or S is None:
            return {"error_response": {"ok": False, "state": "ERROR", "message": self.no_data_message}}
        return prepare_fit_scan_context_arrays(E, S, raw)

    def _fit_range_scan_core(self, raw: dict[str, Any], cancel_event: threading.Event | None = None, progress_cb: Any | None = None) -> dict[str, Any]:
        """Scan candidate fit windows and return a normal scan summary."""
        ctx = self._prepare_fit_scan_context(raw)
        if "error_response" in ctx:
            return ctx["error_response"]

        E = ctx["E"]
        S = ctx["S"]
        pairs = ctx["pairs"]
        scan_config = ctx["scan_config"]
        raw_main_peak = ctx["raw_main_peak"]
        target_rb = float(ctx["target_rb"])
        max_results = int(ctx["max_results"])
        actual_threads = int(ctx["actual_threads"])
        mode = int(ctx["mode"])
        fit_linear = bool(ctx["fit_linear"])
        fit_wls = bool(ctx["fit_wls"])
        e_axis_payload = finite_float_list(E)

        best_target_payload_cache: dict[str, Any] | None = None
        best_target_payload_key: tuple[Any, ...] | None = None

        def make_fit_curve_payload(row: dict[str, Any] | None, *, state: str, message: str) -> dict[str, Any] | None:
            return make_fit_scan_curve_payload(
                row,
                E=E,
                S=S,
                e_axis_payload=e_axis_payload,
                scan_config=scan_config,
                target_rb=target_rb,
                mode=mode,
                fit_linear=fit_linear,
                fit_wls=fit_wls,
                state=state,
                message=message,
            )

        def make_target_best_fit(row: dict[str, Any] | None) -> dict[str, Any] | None:
            nonlocal best_target_payload_cache, best_target_payload_key
            if row is None:
                return None
            key = (
                float(row.get("scan_candidate_e_min", row.get("fit_e_min", float("nan")))),
                float(row.get("scan_candidate_e_max", row.get("fit_e_max", float("nan")))),
                float(row.get("e_incident_rb_primary", float("nan"))),
                float(row.get("nrmse", float("nan"))),
            )
            if best_target_payload_cache is not None and key == best_target_payload_key:
                return best_target_payload_cache
            best_target_payload_cache = make_fit_curve_payload(
                row,
                state="RUNNING",
                message="Current best target fit from completed scan ranges.",
            )
            best_target_payload_key = key
            return best_target_payload_cache

        def progress_reporter(state: dict[str, Any], force: bool = False) -> None:
            if progress_cb is None:
                return
            progress_cb(
                scan_total=state["scan_total"],
                scan_completed=state["scan_completed"],
                scan_success=state["scan_success"],
                scan_failed=state["scan_failed"],
                scan_target_met=state["scan_target_met"],
                scan_accepted=state["scan_accepted"],
                scan_best_target_fit=make_target_best_fit(state.get("scan_best_target_row")),
                scan_threads=state["scan_threads"],
                raw_main_peak_center=float(raw_main_peak.get("raw_main_peak_center", float("nan"))),
                raw_main_peak_sigma=float(raw_main_peak.get("raw_main_peak_sigma", float("nan"))),
                raw_main_peak_body_low=float(raw_main_peak.get("raw_main_peak_body_low", float("nan"))),
                raw_main_peak_body_high=float(raw_main_peak.get("raw_main_peak_body_high", float("nan"))),
                cancel_requested=state["cancel_requested"],
                scan_first_fit_error=state["scan_first_fit_error"],
            )

        run_state = run_fit_scan_pairs(
            E=E,
            S=S,
            pairs=pairs,
            scan_config=scan_config,
            actual_threads=actual_threads,
            cancel_event=cancel_event,
            progress_reporter=progress_reporter,
        )
        successful: list[dict[str, Any]] = run_state["successful"]
        failed_count = int(run_state["failed_count"])
        first_fit_error = str(run_state["first_fit_error"] or "")
        completed_count = int(run_state["completed_count"])
        cancelled = bool(run_state["cancelled"])

        if not successful:
            if cancelled:
                message = "Fit range scan stopped before any successful fit."
                self.messages.push(message)
                return {
                    "ok": True,
                    "state": "DONE",
                    "message": message,
                    "e_axis": e_axis_payload,
                    "best_fit": None,
                    "best": None,
                    "scan_results": [],
                    "scan_total": int(len(pairs)),
                    "scan_completed": int(completed_count),
                    "scan_success": 0,
                    "scan_failed": int(failed_count),
                    "scan_first_fit_error": first_fit_error,
                    "scan_target_met": 0,
                    "scan_accepted": 0,
                    "scan_best_target_fit": None,
                    "scan_threads": int(actual_threads),
                    "scan_cancelled": True,
                    "target_reached": False,
                    "best_applied": False,
                    "scan_truncated": False,
                    "target_rb": float(target_rb),
                    "fit_linear": bool(fit_linear),
                    "fit_wls": bool(fit_wls),
                    "fit_mode": int(mode),
                    **raw_main_peak,
                }
            detail = f" First error: {first_fit_error}" if first_fit_error else ""
            raise RuntimeError(f"All {len(pairs)} scan fits failed. Try a narrower scan or better initial guesses.{detail}")

        successful, target_met, accepted, target_reached = sort_fit_scan_successes(successful, target_rb)

        target_met_csv_path = ""
        target_met_csv_error = ""
        try:
            target_met_csv_path = _write_target_met_scan_csv(
                target_met,
                panel_name=self.panel_name,
                target_rb=float(target_rb),
                raw_main_peak=raw_main_peak,
            )
        except Exception as exc:
            target_met_csv_error = repr(exc)
            self.messages.push(f"Fit range scan target-met CSV export failed: {exc!r}")

        best = successful[0]
        scan_results = successful[:max_results]
        best_fit = None
        if target_reached:
            best_fit = make_fit_curve_payload(
                best,
                state="DONE",
                message="Fit range scan completed. Target reached. Best range applied.",
            )
            with self._lock:
                self._last_fit_mean = np.asarray(best["fit_mean"], dtype=float).copy()
                self._last_fit_rms = np.asarray(best["fit_rms"], dtype=float).copy()

        if cancelled:
            if target_reached:
                message = "Fit range scan stopped early. Target reached in completed scans. Best range applied."
            else:
                message = "Fit range scan stopped early. Target DeltaE/E was NOT reached in completed scans. Best range was not applied."
        else:
            message = (
                "Fit range scan completed. Target reached. Best range applied."
                if target_reached
                else "Fit range scan completed, but target DeltaE/E was NOT reached. Best range was not applied."
            )
        self.messages.push(
            f"Fit range scan {'stopped early' if cancelled else 'completed'}: "
            f"completed {completed_count}/{len(pairs)}, fit succeeded {len(successful)}, "
            f"target-met {len(target_met)}, accepted {len(accepted)}, threads={actual_threads}; "
            f"best={best['fit_e_min']:.6g}-{best['fit_e_max']:.6g} {self.axis_unit}, "
            f"DeltaE/E={best['e_incident_rb_primary']:.6g}%, "
            f"applied={target_reached}"
        )
        return {
            "ok": True,
            "state": "DONE",
            "message": message,
            "e_axis": e_axis_payload,
            "best_fit": best_fit,
            "best": {k: v for k, v in best.items() if k not in {"fit_curve"}},
            "scan_results": [{k: v for k, v in row.items() if k not in {"fit_curve"}} for row in scan_results],
            "scan_total": int(len(pairs)),
            "scan_completed": int(completed_count),
            "scan_success": int(len(successful)),
            "scan_failed": int(failed_count),
            "scan_first_fit_error": first_fit_error,
            "scan_target_met": int(len(target_met)),
            "scan_accepted": int(len(accepted)),
            "scan_best_target_fit": make_target_best_fit(best) if target_reached else None,
            "scan_threads": int(actual_threads),
            "scan_cancelled": bool(cancelled),
            "target_reached": bool(target_reached),
            "best_applied": bool(target_reached),
            "scan_truncated": bool(len(successful) > len(scan_results)),
            "target_met_csv_path": target_met_csv_path,
            "target_met_csv_error": target_met_csv_error,
            "target_rb": float(target_rb),
            "fit_linear": bool(fit_linear),
            "fit_wls": bool(fit_wls),
            "fit_mode": int(mode),
            **raw_main_peak,
        }
