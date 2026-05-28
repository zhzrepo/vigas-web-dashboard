@echo off
setlocal

rem Clear VIGAS runtime cache, pytest cache, and Python bytecode caches.
rem This script is intended to be run from any directory.

set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%" >nul

echo Cleaning cache directory, pytest cache, and Python __pycache__ directories under: %SCRIPT_DIR%

if exist "cache" (
    rmdir /s /q "cache"
    echo Removed: cache\
) else (
    echo Skipped: cache\ not found
)

if exist ".pytest_cache" (
    rmdir /s /q ".pytest_cache"
    echo Removed: .pytest_cache\
) else (
    echo Skipped: .pytest_cache\ not found
)

if exist "data" (
    del /q "data\*" >nul 2>nul
    for /d %%D in ("data\*") do rmdir /s /q "%%D"
    echo Cleared contents of: data\
) else (
    mkdir "data"
    echo Created empty: data\
)

for /d /r %%D in (__pycache__) do (
    if exist "%%D" rmdir /s /q "%%D"
)

echo Removed all __pycache__ directories.
echo Done.

popd >nul
endlocal
