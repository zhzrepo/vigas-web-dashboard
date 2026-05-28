from __future__ import annotations

"""Small ctypes wrapper for the Andor SDK2 camera library.

The wrapper intentionally covers only the SDK2 calls needed by the VIGAS CCD
Agent protocol.  It keeps SDK-specific details out of the HTTP/WebSocket agent
and out of the main VIGAS backend.
"""

import ctypes as C
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


# Common Andor SDK2 return codes used by this agent.  The numeric values are
# stable in the SDK2 atmcdLXd.h / atmcd32d.h headers.
DRV_SUCCESS = 20002
DRV_VXDNOTINSTALLED = 20003
DRV_ERROR_SCAN = 20004
DRV_ERROR_CHECK_SUM = 20005
DRV_ERROR_FILELOAD = 20006
DRV_UNKNOWN_FUNCTION = 20012
DRV_ERROR_ACK = 20013
DRV_ACQUIRING = 20072
DRV_IDLE = 20073
DRV_NO_NEW_DATA = 20024
DRV_TEMP_OFF = 20034
DRV_TEMP_NOT_STABILIZED = 20035
DRV_TEMP_STABILIZED = 20036
DRV_TEMP_NOT_REACHED = 20037
DRV_TEMP_DRIFT = 20040
DRV_TEMP_NOT_SUPPORTED = 20039
DRV_TEMP_OUT_RANGE = 20038
DRV_P1INVALID = 20066
DRV_P2INVALID = 20067
DRV_P3INVALID = 20068
DRV_P4INVALID = 20069
DRV_P5INVALID = 20070
DRV_P6INVALID = 20071


RETURN_CODE_NAMES: dict[int, str] = {
    DRV_SUCCESS: "DRV_SUCCESS",
    DRV_VXDNOTINSTALLED: "DRV_VXDNOTINSTALLED",
    DRV_ERROR_SCAN: "DRV_ERROR_SCAN",
    DRV_ERROR_CHECK_SUM: "DRV_ERROR_CHECK_SUM",
    DRV_ERROR_FILELOAD: "DRV_ERROR_FILELOAD",
    DRV_UNKNOWN_FUNCTION: "DRV_UNKNOWN_FUNCTION",
    DRV_ERROR_ACK: "DRV_ERROR_ACK",
    DRV_ACQUIRING: "DRV_ACQUIRING",
    DRV_IDLE: "DRV_IDLE",
    DRV_NO_NEW_DATA: "DRV_NO_NEW_DATA",
    DRV_TEMP_OFF: "DRV_TEMP_OFF",
    DRV_TEMP_NOT_STABILIZED: "DRV_TEMP_NOT_STABILIZED",
    DRV_TEMP_STABILIZED: "DRV_TEMP_STABILIZED",
    DRV_TEMP_NOT_REACHED: "DRV_TEMP_NOT_REACHED",
    DRV_TEMP_DRIFT: "DRV_TEMP_DRIFT",
    DRV_TEMP_NOT_SUPPORTED: "DRV_TEMP_NOT_SUPPORTED",
    DRV_TEMP_OUT_RANGE: "DRV_TEMP_OUT_RANGE",
    DRV_P1INVALID: "DRV_P1INVALID",
    DRV_P2INVALID: "DRV_P2INVALID",
    DRV_P3INVALID: "DRV_P3INVALID",
    DRV_P4INVALID: "DRV_P4INVALID",
    DRV_P5INVALID: "DRV_P5INVALID",
    DRV_P6INVALID: "DRV_P6INVALID",
}


TEMPERATURE_STATUS_NAMES: dict[int, str] = {
    DRV_SUCCESS: "ok",
    DRV_TEMP_OFF: "cooler_off",
    DRV_TEMP_NOT_STABILIZED: "not_stabilized",
    DRV_TEMP_STABILIZED: "stabilized",
    DRV_TEMP_NOT_REACHED: "not_reached",
    DRV_TEMP_DRIFT: "drift",
    DRV_TEMP_NOT_SUPPORTED: "not_supported",
    DRV_TEMP_OUT_RANGE: "out_of_range",
}


class AndorSDKError(RuntimeError):
    def __init__(self, function_name: str, code: int):
        self.function_name = function_name
        self.code = int(code)
        self.code_name = RETURN_CODE_NAMES.get(self.code, f"UNKNOWN_{self.code}")
        super().__init__(f"{function_name} failed with {self.code_name} ({self.code})")


@dataclass(frozen=True)
class TemperatureReading:
    temperature_c: float | None
    status_code: int
    status: str


class AndorSDK2:
    """Minimal Andor SDK2 wrapper for iXon/iXon Ultra style EMCCD cameras."""

    @staticmethod
    def _resolve_library_path(library_path: str | None) -> str:
        """Resolve either a DLL/shared-library file or an SDK2/SOLIS directory."""
        requested = library_path or "atmcd64d.dll"
        path = Path(requested)
        if path.is_dir():
            # The working shield-room script points to the SOLIS/SDK2 directory,
            # not directly to a DLL.  Add it to the DLL search path and then
            # choose a likely SDK2 library inside it.
            try:
                if hasattr(os, "add_dll_directory"):
                    os.add_dll_directory(str(path))
            except Exception:
                pass
            os.environ["PATH"] = str(path) + os.pathsep + os.environ.get("PATH", "")
            for name in ("atmcd64d.dll", "atmcd32d.dll", "atmcd64.dll", "atmcd32.dll", "libandor.so"):
                candidate = path / name
                if candidate.exists():
                    return str(candidate)
        return str(path)

    def __init__(self, library_path: str | None = None) -> None:
        # If library_path is omitted on Windows, LoadLibrary can still resolve
        # atmcd64d.dll from PATH or the current working directory.  If a SOLIS
        # directory is supplied, _resolve_library_path searches it for the SDK2
        # DLL first.
        self.library_path = self._resolve_library_path(library_path)
        self.lib = C.cdll.LoadLibrary(self.library_path)
        self._configure_signatures()

    def _configure_signatures(self) -> None:
        # Defining the core signatures catches many ctypes conversion mistakes.
        self.lib.Initialize.argtypes = [C.c_char_p]
        self.lib.Initialize.restype = C.c_uint
        self.lib.ShutDown.argtypes = []
        self.lib.ShutDown.restype = C.c_uint
        self.lib.GetDetector.argtypes = [C.POINTER(C.c_int), C.POINTER(C.c_int)]
        self.lib.GetDetector.restype = C.c_uint
        self.lib.SetReadMode.argtypes = [C.c_int]
        self.lib.SetReadMode.restype = C.c_uint
        self.lib.SetAcquisitionMode.argtypes = [C.c_int]
        self.lib.SetAcquisitionMode.restype = C.c_uint
        self.lib.SetTriggerMode.argtypes = [C.c_int]
        self.lib.SetTriggerMode.restype = C.c_uint
        self.lib.SetExposureTime.argtypes = [C.c_float]
        self.lib.SetExposureTime.restype = C.c_uint
        self.lib.SetImage.argtypes = [C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int]
        self.lib.SetImage.restype = C.c_uint
        self.lib.SetTemperature.argtypes = [C.c_int]
        self.lib.SetTemperature.restype = C.c_uint
        self.lib.GetTemperature.argtypes = [C.POINTER(C.c_int)]
        self.lib.GetTemperature.restype = C.c_uint
        self.lib.CoolerON.argtypes = []
        self.lib.CoolerON.restype = C.c_uint
        self.lib.CoolerOFF.argtypes = []
        self.lib.CoolerOFF.restype = C.c_uint
        self.lib.SetEMCCDGain.argtypes = [C.c_int]
        self.lib.SetEMCCDGain.restype = C.c_uint
        self.lib.GetStatus.argtypes = [C.POINTER(C.c_int)]
        self.lib.GetStatus.restype = C.c_uint
        self.lib.StartAcquisition.argtypes = []
        self.lib.StartAcquisition.restype = C.c_uint
        self.lib.AbortAcquisition.argtypes = []
        self.lib.AbortAcquisition.restype = C.c_uint
        self.lib.WaitForAcquisitionTimeOut.argtypes = [C.c_int]
        self.lib.WaitForAcquisitionTimeOut.restype = C.c_uint
        self.lib.GetMostRecentImage16.argtypes = [C.POINTER(C.c_uint16), C.c_uint]
        self.lib.GetMostRecentImage16.restype = C.c_uint

        # Optional functions exist in most SDK2 builds, but the agent should not
        # fail import if a specific installed DLL omits one of them.
        if hasattr(self.lib, "FreeInternalMemory"):
            self.lib.FreeInternalMemory.argtypes = []
            self.lib.FreeInternalMemory.restype = C.c_uint
        if hasattr(self.lib, "SetEMGainMode"):
            self.lib.SetEMGainMode.argtypes = [C.c_int]
            self.lib.SetEMGainMode.restype = C.c_uint
        if hasattr(self.lib, "GetAcquisitionTimings"):
            self.lib.GetAcquisitionTimings.argtypes = [C.POINTER(C.c_float), C.POINTER(C.c_float), C.POINTER(C.c_float)]
            self.lib.GetAcquisitionTimings.restype = C.c_uint

    @staticmethod
    def return_code_name(code: int) -> str:
        return RETURN_CODE_NAMES.get(int(code), f"UNKNOWN_{int(code)}")

    def _check(self, code: int, function_name: str, ok_codes: Iterable[int] = (DRV_SUCCESS,)) -> int:
        code = int(code)
        if code not in set(ok_codes):
            raise AndorSDKError(function_name, code)
        return code

    def initialize(self, driver_dir: str = "") -> None:
        self._check(self.lib.Initialize(C.c_char_p(driver_dir.encode("utf-8"))), "Initialize")

    def shutdown(self) -> None:
        self._check(self.lib.ShutDown(), "ShutDown")

    def free_internal_memory(self) -> None:
        if hasattr(self.lib, "FreeInternalMemory"):
            self._check(self.lib.FreeInternalMemory(), "FreeInternalMemory")

    def get_detector(self) -> tuple[int, int]:
        width = C.c_int()
        height = C.c_int()
        self._check(self.lib.GetDetector(C.byref(width), C.byref(height)), "GetDetector")
        return int(width.value), int(height.value)

    def set_read_mode_image(self) -> None:
        # SDK2 read mode 4 = Image.
        self._check(self.lib.SetReadMode(C.c_int(4)), "SetReadMode(Image)")

    def set_acquisition_mode_run_till_abort(self) -> None:
        # SDK2 acquisition mode 5 = Run till abort.
        self._check(self.lib.SetAcquisitionMode(C.c_int(5)), "SetAcquisitionMode(Run till abort)")

    def set_trigger_mode(self, mode_code: int) -> None:
        self._check(self.lib.SetTriggerMode(C.c_int(int(mode_code))), "SetTriggerMode")

    def set_exposure_time(self, exposure_s: float) -> None:
        self._check(self.lib.SetExposureTime(C.c_float(float(exposure_s))), "SetExposureTime")

    def set_image(self, *, hbin: int, vbin: int, hstart: int, hend: int, vstart: int, vend: int) -> None:
        self._check(
            self.lib.SetImage(
                C.c_int(int(hbin)),
                C.c_int(int(vbin)),
                C.c_int(int(hstart)),
                C.c_int(int(hend)),
                C.c_int(int(vstart)),
                C.c_int(int(vend)),
            ),
            "SetImage",
        )

    def set_temperature(self, temperature_c: int) -> None:
        self._check(self.lib.SetTemperature(C.c_int(int(temperature_c))), "SetTemperature")

    def cooler_on(self) -> None:
        self._check(self.lib.CoolerON(), "CoolerON")

    def cooler_off(self) -> None:
        self._check(self.lib.CoolerOFF(), "CoolerOFF")

    def get_temperature(self) -> TemperatureReading:
        temp = C.c_int()
        code = int(self.lib.GetTemperature(C.byref(temp)))
        status = TEMPERATURE_STATUS_NAMES.get(code, self.return_code_name(code))
        if code in TEMPERATURE_STATUS_NAMES:
            return TemperatureReading(float(temp.value), code, status)
        raise AndorSDKError("GetTemperature", code)

    def set_em_gain_mode_if_available(self, mode_code: int) -> bool:
        if not hasattr(self.lib, "SetEMGainMode"):
            return False
        self._check(self.lib.SetEMGainMode(C.c_int(int(mode_code))), "SetEMGainMode")
        return True

    def set_emccd_gain(self, gain: int) -> None:
        self._check(self.lib.SetEMCCDGain(C.c_int(int(gain))), "SetEMCCDGain")

    def get_status(self) -> int:
        status = C.c_int()
        self._check(self.lib.GetStatus(C.byref(status)), "GetStatus")
        return int(status.value)

    def start_acquisition(self) -> None:
        self._check(self.lib.StartAcquisition(), "StartAcquisition")

    def abort_acquisition(self) -> None:
        self._check(self.lib.AbortAcquisition(), "AbortAcquisition", ok_codes=(DRV_SUCCESS, DRV_IDLE))

    def wait_for_acquisition_timeout(self, timeout_ms: int) -> bool:
        code = int(self.lib.WaitForAcquisitionTimeOut(C.c_int(int(timeout_ms))))
        if code == DRV_SUCCESS:
            return True
        if code in (DRV_NO_NEW_DATA, DRV_IDLE):
            return False
        raise AndorSDKError("WaitForAcquisitionTimeOut", code)

    def get_most_recent_image16(self, n_pixels: int) -> C.Array[C.c_uint16]:
        buffer = (C.c_uint16 * int(n_pixels))()
        self._check(self.lib.GetMostRecentImage16(buffer, C.c_uint(int(n_pixels))), "GetMostRecentImage16")
        return buffer

    def get_acquisition_timings(self) -> tuple[float, float, float] | None:
        if not hasattr(self.lib, "GetAcquisitionTimings"):
            return None
        exposure = C.c_float()
        accumulate = C.c_float()
        kinetic = C.c_float()
        self._check(
            self.lib.GetAcquisitionTimings(C.byref(exposure), C.byref(accumulate), C.byref(kinetic)),
            "GetAcquisitionTimings",
        )
        return float(exposure.value), float(accumulate.value), float(kinetic.value)
