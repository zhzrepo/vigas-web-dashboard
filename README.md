# VIGAS Web Dashboard

A Flask-based web dashboard for the VIGAS project. It integrates calculation tools, ICSim simulation control, gamma-spectrum analysis, flux analysis, polarization analysis, and CCD live-view utilities into one browser-based interface.

This project is under active development and is mainly intended for VIGAS laboratory operation, data analysis, and instrument-control workflows.

The dashboard is intended for local laboratory use and LAN deployment. It can run with a simulated camera for development, or proxy frames from an external CCD camera agent for real hardware operation.

## Features

### Unified web dashboard

The old independent pages have been merged into one single-page dashboard:

```text
/app#calculation
/app#icsim
/app#spectrum
/app#flux
/app#polar
/app#ccd
```

Legacy routes such as `/ics`, `/cs`, `/icsim`, `/spectrum`, `/flux`, and `/polar` redirect to the corresponding dashboard panels.

### Calculation panel

- Inverse Compton scattering energy-angle calculator.
- Compton scattering energy-angle calculator.
- Plotly-based interactive plots.

### ICSim panel

- Creates and runs ICSim input configurations from the web interface.
- Supports native Linux execution and Windows/WSL-based workflows.
- Reads binary photon output files and plots energy, relative bandwidth, flux, and related quantities.
- Uses a process-wide simulation lock to avoid conflicts in the shared ICSim build directory.

### Spectrum panel

- Loads spectrum data from supported experimental files, including ROOT and N42-style data workflows.
- Performs histogram generation, calibration, peak fitting, and calculation of source-related quantities.
- Supports Gaussian, split-Gaussian, and exponentially modified Gaussian fitting modes.
- Includes fit-range scanning, target filtering, regularization settings, and scan result reporting.
- Separates spectrum loading, fitting, scan execution, regularization, and time parsing into service modules for maintainability.

### Flux panel

- Loads photon-number / flux data and displays either histogram-style plots or time-series scatter plots.
- Uses a flux-specific fitting workflow instead of reusing the spectrum ROI logic.
- Supports calculation outputs such as correction factor, photon number, and relative-bandwidth / flux-ratio style plots.

### Polarization panel

- Supports text input and variable-size table input for detector counts.
- Supports detector azimuth auto-fill with uniform angular spacing.
- Calculates normalized detector-count modulation curves and average modulation curves.
- Uses the same backend data structure for text and table input modes.

### CCD panel

- Provides a unified CCD camera interface through the VIGAS backend.
- Supports `FakeCamera` for local development and an external CCD Agent for real camera operation.
- Uses a backend-proxied WebSocket stream:

```text
camera agent -> VIGAS backend -> browser frontend
```

- Streams each CCD frame as JSON metadata plus binary little-endian `uint16` image data.
- Provides live view, single-shot acquisition, drag-to-zoom, reset zoom, snapshot export, colormap selection, auto scaling, histogram display, and spot-center tracking.
- Supports backend-side CCD analysis metadata such as display limits, spot center, and RMS radius.
- The included `agents/andor_ixon885_agent/` package provides a standalone Andor iXon 885 CCD Agent compatible with the main backend protocol.

## Project structure

```text
vigas-web-dashboard/
├── app.py                         # Flask application factory
├── server.py                      # Waitress production-style entry point
├── server_runtime.py              # Runtime services and cleanup hooks
├── routes/                        # HTTP API routes and page routes
├── services/                      # Calculation, fitting, scan, CCD, and analysis services
├── static/                        # CSS, JavaScript, and local frontend vendor assets
├── templates/                     # Jinja templates and dashboard panel templates
├── agents/andor_ixon885_agent/    # Standalone Andor iXon 885 CCD Agent
├── tests/                         # Pytest test suite
├── run_linux.sh                   # Linux/macOS launcher
├── run_windows.bat                # Windows launcher
├── clear_cache_pycache.sh          # Cache cleanup helper
├── clear_cache_pycache.bat         # Windows cache cleanup helper
└── requirements.txt               # Python dependencies
```

## Requirements

Python 3.10 or newer is recommended. Main dashboard dependencies are listed in `requirements.txt`. The current main dependencies are Flask, NumPy, SciPy, Uproot, Waitress, and Pytest.

Install dependencies with:

```bash
python -m pip install -r requirements.txt
```

The frontend vendor files are included locally under `static/vendor/`, so Bootstrap and Plotly do not need to be downloaded at runtime.

## Quick start

### Linux / macOS

```bash
cd vigas-web-dashboard
python -m pip install -r requirements.txt
chmod +x run_linux.sh
./run_linux.sh
```

Then open:

```text
http://127.0.0.1:20011/app
```

### Windows

Edit the conda environment name in `run_windows.bat` if needed:

```bat
set "CONDA_ENV=vigas"
```

Then double-click `run_windows.bat`, or run it from a terminal.

After startup, open:

```text
http://127.0.0.1:20011/app
```

### Manual start

For normal use:

```bash
python server.py
```

For local Flask debugging:

```bash
python app.py
```

## LAN access

By default, the Waitress server listens on all network interfaces:

```text
0.0.0.0:20011
```

Other computers on the same LAN can open:

```text
http://<server-ip>:20011/app
```

Make sure the operating-system firewall allows access to the configured HTTP port and CCD WebSocket port.

## Environment variables

Common backend settings:

| Variable | Default | Description |
|---|---:|---|
| `VIGAS_SERVER_HOST` | `0.0.0.0` | HTTP server host for `server.py`. |
| `VIGAS_SERVER_PORT` | `20011` | HTTP server port. |
| `VIGAS_SERVER_THREADS` | `8` | Waitress worker threads. |
| `VIGAS_CCD_WS_HOST` | `0.0.0.0` | CCD WebSocket host. |
| `VIGAS_CCD_WS_PORT` | `20012` | CCD WebSocket port. |
| `VIGAS_CCD_AGENT_HOST` | `<camera-agent-ip>` | Default external CCD Agent host. |
| `VIGAS_CCD_AGENT_PORT` | `20013` | Default external CCD Agent port. |
| `VIGAS_CCD_AGENT_WS_PATH` | `/ws/frames` | External CCD Agent frame stream path. |
| `ICSIM_DIR` | `~/ICSim/Build` | Native ICSim build directory. |
| `ICSIM_EXE` | `ICSim` | ICSim executable name. |

Example:

```bash
export VIGAS_SERVER_HOST=0.0.0.0
export VIGAS_SERVER_PORT=20011
export VIGAS_CCD_WS_PORT=20012
python server.py
```

## CCD Agent

The main dashboard can use either the built-in `FakeCamera` or an external CCD Agent.

The Andor iXon 885 agent is located at:

```text
agents/andor_ixon885_agent/
```

Install the agent dependencies on the camera-control computer:

```bash
cd agents/andor_ixon885_agent
python -m pip install -r requirements.txt
```

Run the agent:

```bash
python app.py --host 0.0.0.0 --port 20013
```

Then in the VIGAS CCD panel, select `CCD Agent` and set:

```text
Agent host: <camera-computer-ip>
Agent port: 20013
```

For hardware-free testing:

```bash
python app.py --simulate --host 0.0.0.0 --port 20013
```

See `agents/andor_ixon885_agent/README.md` for details about SDK2, pylablib, heartbeat protection, cooler behavior, and camera settings.

## Running tests

```bash
pytest
```

The current tests cover selected spectrum fitting behavior, N42 histogram handling, scan scoring, regularization options, time parsing, and CCD coordinate transforms.

## Cache and generated files

The project intentionally ignores runtime/generated data such as:

```text
cache/
*.bin
*.root
*.n42
input.in
__pycache__/
.pytest_cache/
```

Use the cleanup helpers when needed:

```bash
./clear_cache_pycache.sh
```

or on Windows:

```bat
clear_cache_pycache.bat
```



