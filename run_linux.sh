#!/usr/bin/env bash
set -e

# Always switch to the directory where this script is located.
# This makes the script work even when it is started from a shortcut.
cd "$(dirname "$0")"

echo "Starting VIGAS Web Dashboard server..."
echo "Project directory: $(pwd)"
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

# ================================
# Numeric worker defaults
# ================================
# Fit range scan uses Python process workers. Keep BLAS/OpenMP libraries
# single-threaded inside each worker to avoid CPU over-subscription.
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-1}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"
export NUMEXPR_NUM_THREADS="${NUMEXPR_NUM_THREADS:-1}"

echo "Using Python:"
"$PYTHON_EXE" -c "import sys; print(sys.executable)"
echo

# ================================
# VIGAS backend service defaults
# ================================
# VIGAS HTTP backend listens on all network interfaces and port 20011 by default.
export VIGAS_SERVER_HOST="${VIGAS_SERVER_HOST:-0.0.0.0}"
export VIGAS_SERVER_PORT="${VIGAS_SERVER_PORT:-20011}"

# ================================
# CCD port defaults
# ================================
# FakeCamera / VIGAS CCD WebSocket stream listens on 20012 by default.
# External CCD Agent, including Andor iXon 885 Agent, listens on 20013 by default.
export VIGAS_CCD_WS_PORT="${VIGAS_CCD_WS_PORT:-20012}"
export VIGAS_CCD_AGENT_PORT="${VIGAS_CCD_AGENT_PORT:-20013}"

echo "VIGAS backend host: $VIGAS_SERVER_HOST"
echo "VIGAS backend port: $VIGAS_SERVER_PORT"
echo "CCD WebSocket port: $VIGAS_CCD_WS_PORT"
echo "CCD Agent default port: $VIGAS_CCD_AGENT_PORT"
echo

"$PYTHON_EXE" -u server.py

echo
echo "Server has stopped."