#!/usr/bin/env bash
set -e

# Always switch to the directory where this script is located.
# This makes the script work even when it is started from a shortcut.
cd "$(dirname "$0")"

echo "Starting VIGAS Andor iXon 885 CCD Agent..."
echo "Agent directory: $(pwd)"
echo

# ================================
# Conda environment configuration
# ================================
# Modify this to your actual conda environment name.
CONDA_ENV="vigas"

echo "Activating conda environment: $CONDA_ENV"
echo

# Search common conda installation paths.
# Keep the original PATH-based lookup, and also search the lab control-room path
# when this script is launched from Git Bash/MSYS or WSL on Windows.
CONDA_SH=""
if command -v conda >/dev/null 2>&1; then
    CONDA_BASE="$(conda info --base 2>/dev/null || true)"
    if [ -n "$CONDA_BASE" ] && [ -f "$CONDA_BASE/etc/profile.d/conda.sh" ]; then
        CONDA_SH="$CONDA_BASE/etc/profile.d/conda.sh"
    fi
fi

if [ -z "$CONDA_SH" ]; then
    for candidate in \
        "$HOME/anaconda3/etc/profile.d/conda.sh" \
        "$HOME/miniconda3/etc/profile.d/conda.sh" \
        "/opt/anaconda3/etc/profile.d/conda.sh" \
        "/opt/miniconda3/etc/profile.d/conda.sh" \
        "/d/anaconda3/etc/profile.d/conda.sh" \
        "/mnt/d/anaconda3/etc/profile.d/conda.sh"; do
        if [ -f "$candidate" ]; then
            CONDA_SH="$candidate"
            break
        fi
    done
fi

if [ -z "$CONDA_SH" ]; then
    echo "ERROR: conda was not found."
    echo "Checked PATH, HOME Anaconda/Miniconda paths, /opt paths, and D: Anaconda paths."
    exit 1
fi

echo "Using conda initialization script: $CONDA_SH"
source "$CONDA_SH"
conda activate "$CONDA_ENV"

# Linux/macOS conda uses bin/python; Windows conda under Git Bash uses python.exe.
if [ -n "${CONDA_PREFIX:-}" ] && [ -x "$CONDA_PREFIX/bin/python" ]; then
    PYTHON_EXE="$CONDA_PREFIX/bin/python"
elif [ -n "${CONDA_PREFIX:-}" ] && [ -x "$CONDA_PREFIX/python.exe" ]; then
    PYTHON_EXE="$CONDA_PREFIX/python.exe"
else
    PYTHON_EXE="python"
fi
echo "Using Python:"
"$PYTHON_EXE" -c "import sys; print(sys.executable)"
echo

# ================================
# Andor CCD Agent defaults
# ================================
# Agent host defaults to all network interfaces so the VIGAS backend can connect from another PC.
# Agent port defaults to 20013. Override by setting ANDOR_AGENT_PORT before running this script.
export ANDOR_AGENT_HOST="${ANDOR_AGENT_HOST:-0.0.0.0}"
export ANDOR_AGENT_PORT="${ANDOR_AGENT_PORT:-20013}"

# Initialize the SDK camera and request cooler-on as soon as this agent starts.
# Acquisition still starts only after VIGAS sends Start Live.
export ANDOR_AGENT_CONNECT_ON_STARTUP="${ANDOR_AGENT_CONNECT_ON_STARTUP:-1}"
export ANDOR_AGENT_COOLER_ON_STARTUP="${ANDOR_AGENT_COOLER_ON_STARTUP:-1}"

# Cooler is not turned off on disconnect or heartbeat timeout.
# Set to 1 only if closing the agent should also turn the cooler off.
export ANDOR_AGENT_COOLER_OFF_ON_EXIT="${ANDOR_AGENT_COOLER_OFF_ON_EXIT:-0}"

# ================================
# Andor SDK2 / real-camera backend
# ================================
# CCD.py on the shield-room camera computer uses pylablib with:
#     pll.par["devices/dlls/andor_sdk2"] = "C:\Program Files\Andor SOLIS"
# The agent now uses the same pylablib backend by default.
#
# You can override the SDK2 path by either:
#   1) exporting ANDOR_SDK2_PATH before running this script, or
#   2) passing the path as the first argument, for example:
#      ./run_linux.sh 'C:\Program Files\Andor SOLIS'
if [ $# -ge 1 ] && [ -n "$1" ]; then
    export ANDOR_SDK2_PATH="$1"
fi
export ANDOR_CAMERA_BACKEND="${ANDOR_CAMERA_BACKEND:-pylablib}"

if [ -z "${ANDOR_SDK2_PATH:-}" ]; then
    if [ -d "/c/Program Files/Andor SOLIS" ] || [ -d "/mnt/c/Program Files/Andor SOLIS" ]; then
        export ANDOR_SDK2_PATH='C:\Program Files\Andor SOLIS'
    else
        export ANDOR_SDK2_PATH="/usr/local/lib"
    fi
fi
export ANDOR_DRIVER_DIR="${ANDOR_DRIVER_DIR:-$ANDOR_SDK2_PATH}"

# Add the SDK2/SOLIS folder to PATH/LD_LIBRARY_PATH so dependent libraries can be found.
if [ -d "$ANDOR_SDK2_PATH" ]; then
    export PATH="$ANDOR_SDK2_PATH:$PATH"
    export LD_LIBRARY_PATH="$ANDOR_SDK2_PATH:${LD_LIBRARY_PATH:-}"
fi

# Legacy ctypes backend example, only if you deliberately switch back:
# export ANDOR_CAMERA_BACKEND=ctypes
# export ANDOR_SDK2_LIBRARY=/usr/local/lib/libandor.so
#
# Optional simulation mode for protocol testing without camera hardware.
# Leave this commented on the real EMCCD computer.
# export ANDOR_SIMULATE=1

echo "Andor Agent host: $ANDOR_AGENT_HOST"
echo "Andor Agent port: $ANDOR_AGENT_PORT"
echo "Camera backend: $ANDOR_CAMERA_BACKEND"
echo "Andor SDK2 path: $ANDOR_SDK2_PATH"
echo "Andor driver dir: $ANDOR_DRIVER_DIR"
echo "Connect camera on startup: $ANDOR_AGENT_CONNECT_ON_STARTUP"
echo "Cooler on at startup: $ANDOR_AGENT_COOLER_ON_STARTUP"
echo "Cooler off on agent exit: $ANDOR_AGENT_COOLER_OFF_ON_EXIT"
echo "Andor simulation mode: ${ANDOR_SIMULATE:-0}"
echo

"$PYTHON_EXE" -u app.py --host "$ANDOR_AGENT_HOST" --port "$ANDOR_AGENT_PORT"

echo
echo "Andor CCD Agent has stopped."
