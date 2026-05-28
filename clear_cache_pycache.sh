#!/usr/bin/env bash
set -euo pipefail

# Clear VIGAS runtime cache, pytest cache, and Python bytecode caches.
# This script is intended to be run from any directory.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "Cleaning cache directory, pytest cache, and Python __pycache__ directories under: $SCRIPT_DIR"

if [ -d "cache" ]; then
    rm -rf "cache"
    echo "Removed: cache/"
else
    echo "Skipped: cache/ not found"
fi

if [ -d ".pytest_cache" ]; then
    rm -rf ".pytest_cache"
    echo "Removed: .pytest_cache/"
else
    echo "Skipped: .pytest_cache/ not found"
fi

if [ -d "data" ]; then
    find "data" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    echo "Cleared contents of: data/"
else
    mkdir -p "data"
    echo "Created empty: data/"
fi

# -prune avoids descending into a directory after it has been selected for removal.
find . -type d -name "__pycache__" -prune -exec rm -rf {} +

echo "Removed all __pycache__ directories."
echo "Done."
