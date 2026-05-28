# VIGAS Andor iXon 885 CCD Agent

This is a standalone camera-agent process for an Andor iXon 885 EMCCD camera. It is designed to match the existing `services/ccd_camera.py` protocol in the VIGAS frontend/backend package.

## Protocol used by the existing VIGAS backend

Control endpoints on the agent computer:

```text
POST /connect
POST /disconnect
POST /settings
POST /start
POST /stop
POST /heartbeat
GET  /status
WS   /ws/frames
```

The frame WebSocket sends, for every frame:

```text
1. JSON text frame: metadata
2. Binary frame: raw little-endian uint16 image bytes
```

The same agent also provides `/api/camera/...` aliases, but the current VIGAS backend uses the short endpoints above.

## Heartbeat and safe shutdown

The VIGAS backend sends `POST /heartbeat` to the CCD Agent every 30 seconds by default. While live acquisition is running, the CCD Agent checks the last heartbeat time and automatically runs `stop()` if no heartbeat has been received for 150 seconds. This protects the real CCD if the VIGAS backend is closed, the control connection is interrupted, or the backend computer loses power.

The heartbeat timing can be adjusted with environment variables if needed:

```text
VIGAS_CCD_AGENT_HEARTBEAT_INTERVAL_SECONDS=30     # VIGAS backend side
ANDOR_AGENT_HEARTBEAT_TIMEOUT_SECONDS=150         # CCD Agent side
ANDOR_AGENT_HEARTBEAT_CHECK_INTERVAL_SECONDS=5    # CCD Agent side
ANDOR_AGENT_CONNECT_ON_STARTUP=1                  # CCD Agent side; initialize SDK camera as soon as agent starts
ANDOR_AGENT_COOLER_ON_STARTUP=1                   # CCD Agent side; request CoolerON during startup initialization
ANDOR_AGENT_TARGET_TEMPERATURE_C=-70              # optional CCD Agent startup target temperature
ANDOR_AGENT_COOLER_OFF_ON_EXIT=0                  # CCD Agent side; set to 1 only when agent exit means experiment end
```

By default, the standalone Andor Agent initializes the SDK camera and requests `CoolerON` immediately when the agent process starts. This lets the EMCCD begin cooling before the browser/VIGAS backend presses **Connect** or **Start Live**. Set `ANDOR_AGENT_CONNECT_ON_STARTUP=0` if you want the older lazy behavior. Set `ANDOR_AGENT_TARGET_TEMPERATURE_C` to override the default target temperature used by the agent startup path.

Heartbeat timeout stops live acquisition only. It does not release the camera and does not turn the cooler off.

`POST /disconnect` stops live acquisition and releases the SDK camera handle, but it does not explicitly turn the cooler off. When the CCD Agent exits normally, it follows the same policy by default. Set `ANDOR_AGENT_COOLER_OFF_ON_EXIT=1` only if normal agent exit should also turn the cooler off.

## Install

On the camera-control computer:

```bash
cd agents/andor_ixon885_agent
python -m pip install -r requirements.txt
```

The Andor SDK2 driver/library must already be installed on that computer.

The default real-camera backend is now `pylablib`, because the known working
shield-room control script uses pylablib and this SDK2 path:

```python
pll.par["devices/dlls/andor_sdk2"] = r"C:\Program Files\Andor SOLIS"
```

Typical Windows setting:

```bat
set ANDOR_CAMERA_BACKEND=pylablib
set ANDOR_SDK2_PATH=C:\Program Files\Andor SOLIS
```

The Windows launcher also accepts the SDK2/SOLIS path as the first argument:

```bat
run_windows.bat "C:\Program Files\Andor SOLIS"
```

Typical Linux setting, if applicable:

```bash
export ANDOR_CAMERA_BACKEND=pylablib
export ANDOR_SDK2_PATH=/usr/local/lib
```

A legacy ctypes backend is still available if needed:

```bat
set ANDOR_CAMERA_BACKEND=ctypes
set ANDOR_SDK2_LIBRARY=C:\Program Files\Andor SOLIS\atmcd64d.dll
```

## Run with the real camera

```bash
python app.py --host 0.0.0.0 --port 20013
```

Then in the VIGAS CCD page select `CCD Agent` and use:

```text
Agent host: <camera-agent-ip>
Agent port: 20013
```


## Test without hardware

You can test the VIGAS backend proxy and frontend stream before connecting the real camera:

```bash
python app.py --simulate --host 0.0.0.0 --port 20013
```

or:

```bash
set ANDOR_SIMULATE=1
python app.py --host 0.0.0.0 --port 20013
```

`run_windows.bat` and `run_linux.sh` now leave simulation mode commented out by
default, so the real camera is used unless you explicitly set `ANDOR_SIMULATE=1`.

## Settings mapping

The existing VIGAS frontend sends:

```json
{
  "camera_source": "ccd_agent",
  "exposure_ms": 100,
  "gain": 0,
  "settings": {
    "width": 1024,
    "height": 1024,
    "exposure_ms": 100,
    "gain": 0
  }
}
```

This agent maps:

```text
exposure_ms -> Andor SetExposureTime(exposure_ms / 1000)
gain        -> Andor SetEMCCDGain(gain)
```

The current VIGAS backend clips `gain` to `0..300`, so the agent uses the same range.

Optional extra keys accepted by the agent:

```text
trigger_mode: internal | external | external_start | external_exposure | software
target_temperature_c or temperature_c
cooler: true | false
hbin, vbin
em_gain_mode
```

## Notes

- Close Solis or any other software that already owns the Andor camera before starting the agent.
- The agent uses a single acquisition thread, because SDK2 camera calls should not be driven concurrently from multiple threads.
- The agent only sends raw frames and metadata. Auto-scale, spot center, RMS radius, thresholding, and other image-analysis metadata remain in the VIGAS backend proxy layer.
