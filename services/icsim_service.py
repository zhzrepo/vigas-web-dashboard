from __future__ import annotations

import getpass
import os
import shlex
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from .common import MessageBuffer, as_float, as_int, clean_str, finite_float_list, finite_nested, safe_relative_path


WSL_DISTRO = os.getenv("WSL_DISTRO", "Ubuntu-24.04")
IS_WINDOWS = os.name == "nt"
EXE_NAME = os.getenv("ICSIM_EXE", "ICSim")
DEFAULT_NATIVE_BUILD_DIR = Path(os.getenv("ICSIM_DIR", str(Path.home() / "ICSim" / "Build"))).expanduser()
DEFAULT_WSL_USER = "acclab" if IS_WINDOWS else getpass.getuser()

NDOTS = 10000
MAX_PIXELS = 512
OUTPUT_STABLE_CHECKS = int(os.getenv("ICSIM_OUTPUT_STABLE_CHECKS", "20"))
OUTPUT_STABLE_INTERVAL = float(os.getenv("ICSIM_OUTPUT_STABLE_INTERVAL", "0.25"))
WINDOWS_RUN_TIMEOUT = float(os.getenv("ICSIM_RUN_TIMEOUT", "0"))
WINDOWS_NO_ACTIVITY_TIMEOUT = float(os.getenv("ICSIM_NO_ACTIVITY_TIMEOUT", "120"))
WINDOWS_STATUS_INTERVAL = float(os.getenv("ICSIM_STATUS_INTERVAL", "5"))

photon_dtype = np.dtype([
    ("E", np.float64),
    ("pos_x", np.float64),
    ("pos_y", np.float64),
    ("pos_z", np.float64),
    ("mom_x", np.float64),
    ("mom_y", np.float64),
    ("mom_z", np.float64),
    ("S1", np.float64),
    ("S2", np.float64),
    ("S3", np.float64),
    ("weight", np.float64),
])


# The ICSim executable writes fixed filenames (input.in/output.bin/logs) in the
# shared Build directory. Keep only one simulation process active across all
# browser sessions handled by this Flask process.
_GLOBAL_SIMULATION_LOCK = threading.Lock()


def read_photon_file(filename: str | Path) -> np.ndarray:
    return np.fromfile(filename, dtype=photon_dtype)


def clean_wsl_user(user: Any) -> str:
    """Return a shell-safe WSL username for path construction."""
    raw = clean_str(user, DEFAULT_WSL_USER)
    safe = "".join(ch for ch in raw if ch.isalnum() or ch in "._-")
    return safe or DEFAULT_WSL_USER


class ICSimService:
    """Run ICSim and post-process photon binary output for the web UI."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._task: threading.Thread | None = None
        self._state = "IDLE"
        self._busy_action: str | None = None
        self._photons: np.ndarray | None = None
        self._last_output_path = ""
        self._wsl_user = DEFAULT_WSL_USER
        self.messages = MessageBuffer(maxlen=100)
        self.messages.push("Welcome to ICSim Web.", with_time=False)

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def _set_state(self, state: str) -> None:
        with self._lock:
            self._state = state
            if state != "RUNNING":
                self._busy_action = None

    def _is_busy_unlocked(self) -> bool:
        task_is_alive = self._task is not None and self._task.is_alive()
        return self._state == "RUNNING" or task_is_alive or self._busy_action is not None

    def _busy_message_unlocked(self) -> str:
        if self._busy_action == "simulation" or (self._task is not None and self._task.is_alive()):
            return "Simulation is already running."
        if self._busy_action == "plotting":
            return "Plot update is already running."
        return "Another ICSim operation is already running."

    def status(self) -> dict[str, Any]:
        with self._lock:
            n = 0 if self._photons is None else int(len(self._photons))
            state = self._state
            out = self._last_output_path
        return {
            "ok": True,
            "state": state,
            "n_photons": n,
            "output_path": out,
            "message": self.messages.text(),
        }

    def set_wsl_user(self, user: str) -> None:
        user = clean_wsl_user(user)
        with self._lock:
            self._wsl_user = user
        self.messages.push(f"WSL user set to: {user}")

    def get_sim_paths(self) -> tuple[str, str, Path]:
        if IS_WINDOWS:
            user = clean_wsl_user(self._wsl_user)
            dir_posix = f"/home/{user}/{EXE_NAME}/Build"
            exe_posix = f"{dir_posix}/{EXE_NAME}"
            dir_py = Path(rf"\\wsl.localhost\{WSL_DISTRO}\home\{user}\{EXE_NAME}\Build")
        else:
            dir_py = DEFAULT_NATIVE_BUILD_DIR
            dir_posix = str(dir_py)
            exe_posix = str(dir_py / EXE_NAME)
        return dir_posix, exe_posix, dir_py

    @staticmethod
    def default_params() -> dict[str, Any]:
        return {
            "E_e": 300.0,
            "sigE_e": 0.1,
            "nE_e": 5.0,
            "sigX_e": 30.0,
            "sigY_e": 30.0,
            "sigZ_e": 10.0,
            "nX_e": 5.0,
            "nY_e": 5.0,
            "nZ_e": 5.0,
            "emitX": 1.0,
            "emitY": 1.0,
            "alphaX": 0.0,
            "alphaY": 0.0,
            "beamCharge": 200.0,
            "WL": 800.0,
            "sigWL": 0.53,
            "nWL_L": 5.0,
            "sigX_L": 10.0,
            "sigY_L": 10.0,
            "sigZ_L": 2.0,
            "pulseEnergy": 1.0,
            "S1": 0.0,
            "S2": 0.0,
            "S3": 1.0,
            "e_i": 180.0,
            "Mode": 1,
            "nSteps": 500,
            "N_total": 1000000,
            "Threads": 28,
            "USER": DEFAULT_WSL_USER,
            "Output": "output.bin",
        }

    @classmethod
    def snapshot_params(cls, raw: dict[str, Any]) -> dict[str, Any]:
        p = cls.default_params()
        for k in list(p.keys()):
            if k not in raw:
                continue
            if k in {"Mode", "nSteps", "N_total", "Threads"}:
                p[k] = as_int(raw, k, int(p[k]))
            elif k == "Output":
                p[k] = clean_str(raw[k], "output.bin")
            elif k == "USER":
                p[k] = clean_wsl_user(raw[k])
            else:
                p[k] = as_float(raw, k, float(p[k]))
        return p

    @staticmethod
    def render_input_in(p: dict[str, Any]) -> str:
        def fmt(x: Any) -> str:
            if isinstance(x, float):
                return f"{x:g}"
            return str(x)

        text = f"""[Electron]
E_e = {fmt(p['E_e'])}                   // electron beam energy (MeV)
sigE_e = {fmt(p['sigE_e'])}              // Relative rms energy spread of E_e
nE_e = {fmt(p['nE_e'])}                  // Gaussian tail cutoff
sigX_e = {fmt(p['sigX_e'])}                 // rms size in X direction (um)
sigY_e = {fmt(p['sigY_e'])}                 // rms size in Y direction (um)
sigZ_e = {fmt(p['sigZ_e'])}                  // pulse length (ps)
nX_e = {fmt(p['nX_e'])}                    // Gaussian tail cutoff
nY_e = {fmt(p['nY_e'])}                    // Gaussian tail cutoff
nZ_e = {fmt(p['nZ_e'])}                    // Gaussian tail cutoff
emitX = {fmt(p['emitX'])}                 // normalized rms emittance in X direction (mm*mrad)
emitY = {fmt(p['emitY'])}                 // normalized rms emittance in Y direction (mm*mrad)
alphaX = {fmt(p['alphaX'])}                  // Twiss alpha of electron beam in X
alphaY = {fmt(p['alphaY'])}                  // Twiss alpha of electron beam in Y
beamCharge = {fmt(p['beamCharge'])}            // electron beam charge (pC)


[Laser]
WL = {fmt(p['WL'])}                    // wavelength (nm)
sigWL = {fmt(p['sigWL'])}                 // Relative rms spread of wavelength
nWL_L = {fmt(p['nWL_L'])}                   // Gaussian tail cutoff
sigX_L = {fmt(p['sigX_L'])}                 // rms waist size in X (um)
sigY_L = {fmt(p['sigY_L'])}                 // rms waist size in Y (um)
sigZ_L = {fmt(p['sigZ_L'])}                 // pulse length (ps)
pulseEnergy = {fmt(p['pulseEnergy'])}           // laser pulse energy (J)

// When S1^2 + S2^2 + S3^2 < 1, the photon is partially polarized
S1 = {fmt(p['S1'])}                      // Stokes parameter S1
S2 = {fmt(p['S2'])}                      // Stokes parameter S2
S3 = {fmt(p['S3'])}                      // Stokes parameter S3


[Setup]
// Collision angle between laser and electron beam
e_i = {fmt(p['e_i'])}                   // collision angle (deg)
Mode = {fmt(p['Mode'])}                    // See Appendix
nSteps = {fmt(p['nSteps'])}                // Number of time steps for interaction
N_total = {fmt(p['N_total'])}            // Mode=1: photons; Mode=2: macro-electrons
Threads = {fmt(p['Threads'])}                // Number of threads
Output = {p['Output']}         // output binary file name


// Appendix
// Place 'input.in' and the executable in the same directory.
// Two simulation modes:
//  - Mode1: generates N_total photons following the ICS distribution.
//  - Mode2: simulates N_total macro-electrons.
"""
        return text.replace("\x00", "")

    def write_input_in(self, text: str) -> None:
        dir_posix, _, dir_py = self.get_sim_paths()
        if IS_WINDOWS:
            # Match the working IOC behavior: write input.in through WSL using
            # bash -lc, without forcing a different WSL user with -u. The USER
            # field is used only to construct /home/<USER>/ICSim/Build.
            cmd = [
                "wsl", "-d", WSL_DISTRO,
                "bash", "-lc",
                f'cd "{dir_posix}" && cat > "input.in"',
            ]
            proc = subprocess.run(
                cmd,
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=30,
            )
            if proc.returncode != 0:
                stderr = proc.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"write input.in failed rc={proc.returncode}: {stderr}")
        else:
            dir_py.mkdir(parents=True, exist_ok=True)
            (dir_py / "input.in").write_text(text, encoding="utf-8")

    @staticmethod
    def _tail_text(path: Path, limit: int = 2000) -> str:
        try:
            if not path.exists() or not path.is_file():
                return ""
            data = path.read_bytes()[-limit:]
            return data.decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    @staticmethod
    def _wait_for_output_stable(path: Path, checks: int = 3, interval: float = 0.1) -> bool:
        last_size = -1
        stable = 0
        for _ in range(max(1, checks)):
            if path.exists() and path.is_file():
                size = path.stat().st_size
                if size == last_size and size >= photon_dtype.itemsize:
                    stable += 1
                    if stable >= checks:
                        return True
                else:
                    stable = 0
                    last_size = size
            time.sleep(max(0.01, interval))
        return path.exists() and path.is_file() and path.stat().st_size >= photon_dtype.itemsize

    def _run_wsl_icsim(self, dir_posix: str, exe_posix: str, out_path: Path) -> None:
        """Run ICSim inside WSL from a Windows-hosted Flask process.

        This intentionally mirrors the interactive-shell launch style used by
        the legacy IOC:
            wsl -d <distro> bash -ic 'cd <dir_posix> && <exe_posix>'

        The USER field is used only to build the Linux path
        (/home/<USER>/ICSim/Build) and the Windows UNC path for reading output.
        We do not add ``-u <USER>``.
        """
        cmd = [
            "wsl", "-d", WSL_DISTRO,
            "bash", "-ic",
            f'cd "{dir_posix}" && "{exe_posix}"',
        ]
        self.messages.push("Starting ICSim in WSL using legacy IOC command style.")
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=WINDOWS_RUN_TIMEOUT if WINDOWS_RUN_TIMEOUT > 0 else None,
        )
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            raise RuntimeError(f"ICSim failed rc={proc.returncode}: {stderr}")

        last = -1
        stable = 0
        for _ in range(100):
            if out_path.exists():
                size = out_path.stat().st_size
                if size == last and size >= photon_dtype.itemsize:
                    stable += 1
                    if stable >= 3:
                        break
                else:
                    stable = 0
                    last = size
            time.sleep(0.1)

    def start_simulation(self, raw_params: dict[str, Any]) -> dict[str, Any]:
        params = self.snapshot_params(raw_params)
        wsl_user = clean_wsl_user(params.get("USER", DEFAULT_WSL_USER))

        with self._lock:
            if self._is_busy_unlocked():
                return {"ok": False, "message": self._busy_message_unlocked(), "state": self._state}

        if not _GLOBAL_SIMULATION_LOCK.acquire(blocking=False):
            return {
                "ok": False,
                "message": "Another ICSim simulation is already running in another session.",
                "state": self.state,
            }

        task = threading.Thread(target=self._run_simulation_worker, args=(params,), daemon=True)
        try:
            with self._lock:
                if self._is_busy_unlocked():
                    _GLOBAL_SIMULATION_LOCK.release()
                    return {"ok": False, "message": self._busy_message_unlocked(), "state": self._state}
                self._state = "RUNNING"
                self._busy_action = "simulation"
                self._task = task
                self._wsl_user = wsl_user

            self.messages.clear()
            self.messages.push("Simulation request accepted.")
            self.messages.push(f"WSL user set to: {wsl_user}")
            task.start()
            return {"ok": True, "message": "Simulation started.", "state": "RUNNING"}
        except Exception:
            if _GLOBAL_SIMULATION_LOCK.locked():
                _GLOBAL_SIMULATION_LOCK.release()
            raise

    def _run_simulation_worker(self, params: dict[str, Any]) -> None:
        try:
            input_text = self.render_input_in(params)
            self.write_input_in(input_text)
            self.messages.push("input.in written.")
            dir_posix, exe_posix, dir_py = self.get_sim_paths()

            out_rel = safe_relative_path(str(params.get("Output", "output.bin")))
            out_path = dir_py / out_rel
            if out_path.exists():
                out_path.unlink()
                self.messages.push(f"Old output removed: {out_rel}")

            self.messages.push(f"Running on {'Windows/WSL' if IS_WINDOWS else 'native Linux'}")
            self.messages.push(f"Build dir = {dir_py}")

            if IS_WINDOWS:
                self._run_wsl_icsim(dir_posix, exe_posix, out_path)
            else:
                stdout_log = dir_py / "icsim_stdout.log"
                stderr_log = dir_py / "icsim_stderr.log"
                with stdout_log.open("wb") as stdout_f, stderr_log.open("wb") as stderr_f:
                    proc = subprocess.run(
                        [exe_posix],
                        cwd=str(dir_py),
                        stdin=subprocess.DEVNULL,
                        stdout=stdout_f,
                        stderr=stderr_f,
                    )
                if proc.returncode != 0:
                    stderr = self._tail_text(stderr_log)
                    raise RuntimeError(f"ICSim failed rc={proc.returncode}: {stderr[:2000]}")
                self._wait_for_output_stable(out_path, checks=3, interval=0.1)

            if not out_path.exists():
                stderr = self._tail_text(dir_py / "icsim_stderr.log")
                detail = f" Stderr: {stderr[:1000]}" if stderr else ""
                raise RuntimeError(f"Cannot find output: {out_path}.{detail}")

            if out_path.stat().st_size < photon_dtype.itemsize:
                stderr = self._tail_text(dir_py / "icsim_stderr.log")
                detail = f" Stderr: {stderr[:1000]}" if stderr else ""
                raise RuntimeError(f"Output file is empty or incomplete: {out_path}.{detail}")

            self.messages.push(f"Output ready: {out_rel} ({out_path.stat().st_size} bytes)")

            photons = read_photon_file(out_path)
            with self._lock:
                self._photons = photons
                self._last_output_path = str(out_path)
            self.messages.push(f"Simulation completed. Photons loaded: {len(photons)}")
            self._set_state("DONE")
        except Exception as exc:
            self.messages.push(str(exc)[:2000])
            self._set_state("ERROR")
        finally:
            if _GLOBAL_SIMULATION_LOCK.locked():
                _GLOBAL_SIMULATION_LOCK.release()

    @staticmethod
    def _project_to_plane_arrays(photons: np.ndarray, L: float):
        E = photons["E"] * 1.0e-6
        W = photons["weight"]
        X = photons["pos_x"]
        Y = photons["pos_y"]
        Z = photons["pos_z"]
        Px = photons["mom_x"]
        Py = photons["mom_y"]
        Pz = photons["mom_z"]
        d = L - Z
        eps = 1e-15
        Pz_safe = np.where(np.abs(Pz) < eps, np.copysign(eps, Pz), Pz)
        X_det = X + d * (Px / Pz_safe)
        Y_det = Y + d * (Py / Pz_safe)
        R_det = np.hypot(X_det, Y_det)
        return E, W, X_det, Y_det, R_det

    @staticmethod
    def compute_all_plots(
        photons: np.ndarray,
        *,
        L: float,
        collecting_angle_mrad: float,
        Emin: float,
        Emax: float,
        N_bins: int,
        Angle_RB_flux: float,
        ROI_mrad: float,
        pixels: int,
    ) -> dict[str, Any]:
        E, W, X_det, Y_det, R_det = ICSimService._project_to_plane_arrays(photons, L)

        N_bins = max(2, min(int(N_bins), NDOTS))
        pixels = max(2, min(int(pixels), MAX_PIXELS))
        if Emax <= Emin:
            Emax = Emin + 1.0

        collecting_R = L * np.tan(collecting_angle_mrad * 1e-3)
        keep_collect = R_det <= collecting_R
        bins = np.linspace(Emin, Emax, N_bins + 1)
        centers = 0.5 * (bins[:-1] + bins[1:])
        hist = np.histogram(E[keep_collect], bins=bins, weights=W[keep_collect])[0] if np.any(keep_collect) else np.zeros(N_bins)

        angle_fracs = np.concatenate([np.arange(0.02, 0.2000001, 0.01), np.arange(0.2, 1.0, 0.1)])
        angles_rad = angle_fracs * Angle_RB_flux * 1e-3
        R_limits = L * np.tan(angles_rad)
        sort_idx = np.argsort(R_det)
        R_sorted = R_det[sort_idx]
        E_sorted = E[sort_idx]
        W_sorted = W[sort_idx]

        if W_sorted.size:
            cw = np.cumsum(W_sorted)
            cwe = np.cumsum(W_sorted * E_sorted)
            cwe2 = np.cumsum(W_sorted * E_sorted * E_sorted)
            idxs = np.searchsorted(R_sorted, R_limits, side="left")
            idxm = idxs - 1
            valid = idxs > 0
            idxm_clip = np.clip(idxm, 0, len(cw) - 1)
            wsum = np.where(valid, cw[idxm_clip], 0.0)
            mean = np.divide(cwe[idxm_clip], wsum, out=np.full_like(wsum, np.nan, dtype=float), where=wsum > 0)
            var = np.divide(cwe2[idxm_clip], wsum, out=np.full_like(wsum, np.nan, dtype=float), where=wsum > 0) - mean * mean
            var = np.maximum(var, 0.0)
            rb = np.divide(np.sqrt(var), mean, out=np.zeros_like(mean), where=mean > 0) * 100.0
            total_flux = float(cw[-1])

            calc_n = int(np.searchsorted(R_sorted, collecting_R, side="right"))
            if calc_n > 0:
                i = calc_n - 1
                collecting_flux_calc = float(cw[i])
                mean_calc = float(cwe[i] / collecting_flux_calc) if collecting_flux_calc > 0 else 0.0
                var_calc = float(cwe2[i] / collecting_flux_calc - mean_calc * mean_calc) if collecting_flux_calc > 0 else 0.0
                rb_calc = (np.sqrt(max(var_calc, 0.0)) / mean_calc * 100.0) if mean_calc > 0 else 0.0
            else:
                collecting_flux_calc = 0.0
                rb_calc = 0.0
        else:
            rb = np.zeros_like(R_limits)
            wsum = np.zeros_like(R_limits)
            total_flux = 0.0
            collecting_flux_calc = 0.0
            rb_calc = 0.0

        flux_ratio_calc = collecting_flux_calc / total_flux * 100.0 if total_flux > 0 else 0.0
        flux_ratio_y = (wsum / total_flux * 100.0) if total_flux > 0 else np.zeros_like(wsum)

        RI_R = L * np.tan(ROI_mrad * 1e-3)
        xmin, xmax = -RI_R, RI_R
        ymin, ymax = -RI_R, RI_R
        x_edges = np.linspace(xmin, xmax, pixels + 1)
        y_edges = np.linspace(ymin, ymax, pixels + 1)
        x_centers = 0.5 * (x_edges[:-1] + x_edges[1:]) * 100.0
        y_centers = 0.5 * (y_edges[:-1] + y_edges[1:]) * 100.0

        X_keep = X_det[keep_collect]
        Y_keep = Y_det[keep_collect]
        W_keep = W[keep_collect]
        S1_keep = photons["S1"][keep_collect]
        S2_keep = photons["S2"][keep_collect]
        S3_keep = photons["S3"][keep_collect]
        ps_keep = np.sqrt(S1_keep * S1_keep + S3_keep * S3_keep)

        nx = ny = pixels
        H_img = np.zeros((ny, nx), dtype=float)
        avg_s1 = np.zeros((ny, nx), dtype=float)
        avg_s2 = np.zeros((ny, nx), dtype=float)
        avg_s3 = np.zeros((ny, nx), dtype=float)
        avg_ps = np.zeros((ny, nx), dtype=float)

        if X_keep.size and xmax > xmin and ymax > ymin:
            dx = (xmax - xmin) / nx
            dy = (ymax - ymin) / ny
            ix = np.floor((X_keep - xmin) / dx).astype(np.int64)
            iy = np.floor((Y_keep - ymin) / dy).astype(np.int64)
            ix = np.where(ix == nx, nx - 1, ix)
            iy = np.where(iy == ny, ny - 1, iy)
            mask = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
            if np.any(mask):
                ind = iy[mask] * nx + ix[mask]
                nbin = nx * ny
                wm = W_keep[mask]
                Hw = np.bincount(ind, weights=wm, minlength=nbin)
                H_img = Hw.reshape(ny, nx)
                for src, dst_name in [(S1_keep, "s1"), (S2_keep, "s2"), (S3_keep, "s3"), (ps_keep, "ps")]:
                    num = np.bincount(ind, weights=wm * src[mask], minlength=nbin)
                    avg = np.divide(num, Hw, out=np.zeros_like(num), where=Hw > 0).reshape(ny, nx)
                    if dst_name == "s1":
                        avg_s1 = avg
                    elif dst_name == "s2":
                        avg_s2 = avg
                    elif dst_name == "s3":
                        avg_s3 = avg
                    else:
                        avg_ps = np.clip(avg, 0.0, 1.0)

        hmin = float(np.min(H_img)) if H_img.size else 0.0
        hmax = float(np.max(H_img)) if H_img.size else 0.0
        H_norm = (H_img - hmin) / (hmax - hmin) if hmax > hmin else np.zeros_like(H_img)

        return {
            "spectrum_x": finite_float_list(centers),
            "spectrum_y": finite_float_list(hist),
            "flux_RB_x": finite_float_list(angles_rad * 1e3),
            "RB_y": finite_float_list(rb),
            "flux_y": finite_float_list(wsum),
            "flux_ratio_y": finite_float_list(flux_ratio_y),
            "total_flux": total_flux,
            "collecting_flux": collecting_flux_calc,
            "flux_ratio": flux_ratio_calc,
            "rb": rb_calc,
            # Backward-compatible keys for older cached frontend data.
            "collecting_flux_calc": collecting_flux_calc,
            "flux_ratio_calc": flux_ratio_calc,
            "rb_calc": rb_calc,
            "img_x": finite_float_list(x_centers),
            "img_y": finite_float_list(y_centers),
            "img_data": finite_nested(H_norm),
            "img_s1": finite_nested(avg_s1),
            "img_s2": finite_nested(avg_s2),
            "img_s3": finite_nested(avg_s3),
            "img_ps": finite_nested(avg_ps),
            "img_extent_cm": {
                "xmin": float(xmin * 100.0), "xmax": float(xmax * 100.0),
                "ymin": float(ymin * 100.0), "ymax": float(ymax * 100.0),
            },
        }

    def make_plots(self, raw: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self._is_busy_unlocked():
                message = self._busy_message_unlocked()
                if self._busy_action == "simulation" or (self._task is not None and self._task.is_alive()):
                    message = "Simulation is running. Wait until it is done before updating plots."
                return {"ok": False, "message": message, "state": self._state}

            photons = self._photons if self._photons is not None else None
            if photons is None:
                self._state = "ERROR"
                self._busy_action = None
                return {"ok": False, "message": "No photon data available. Run ICSim first.", "state": "ERROR"}

            self._state = "RUNNING"
            self._busy_action = "plotting"

        try:
            res = self.compute_all_plots(
                photons,
                L=as_float(raw, "distance", 12.0),
                collecting_angle_mrad=as_float(raw, "collecting_angle", 15.0),
                Emin=as_float(raw, "E_min", 0.0),
                Emax=as_float(raw, "E_max", 5.0),
                N_bins=as_int(raw, "N_Bins", 1000),
                Angle_RB_flux=as_float(raw, "Angle_RB_flux", 2.0),
                ROI_mrad=as_float(raw, "ROI_angle", 5.0),
                pixels=as_int(raw, "pixels", 256),
            )
            res["ok"] = True
            res["message"] = "Plot data updated."
            res["state"] = "DONE"
            self.messages.push("Plotting completed.")
            self._set_state("DONE")
            return res
        except Exception as exc:
            self.messages.push(f"Plot failed: {exc!r}")
            self._set_state("ERROR")
            return {"ok": False, "message": repr(exc), "state": "ERROR"}
