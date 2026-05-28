@echo off
setlocal

rem Always switch to the directory where this .bat file is located.
rem This makes the script work even when it is started from a Desktop shortcut.
cd /d "%~dp0"

echo Starting VIGAS Andor iXon 885 CCD Agent...
echo Agent directory: %CD%
echo.

rem ================================
rem Conda environment configuration
rem ================================
rem Modify this to your actual conda environment name.
set "CONDA_ENV=vigas"

rem Search common Anaconda/Miniconda installation paths.
rem Keep the original personal-PC paths, and also search the lab control-room path: D:\anaconda3.
set "CONDA_ACTIVATE="
set "CONDA_ACTIVATE_MODE="

if exist "%USERPROFILE%\anaconda3\Scripts\conda.bat" (
    set "CONDA_ACTIVATE=%USERPROFILE%\anaconda3\Scripts\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "%USERPROFILE%\anaconda3\condabin\conda.bat" (
    set "CONDA_ACTIVATE=%USERPROFILE%\anaconda3\condabin\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "%USERPROFILE%\miniconda3\Scripts\conda.bat" (
    set "CONDA_ACTIVATE=%USERPROFILE%\miniconda3\Scripts\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "%USERPROFILE%\miniconda3\condabin\conda.bat" (
    set "CONDA_ACTIVATE=%USERPROFILE%\miniconda3\condabin\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "D:\anaconda3\Scripts\conda.bat" (
    set "CONDA_ACTIVATE=D:\anaconda3\Scripts\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "D:\anaconda3\condabin\conda.bat" (
    set "CONDA_ACTIVATE=D:\anaconda3\condabin\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "C:\ProgramData\anaconda3\Scripts\conda.bat" (
    set "CONDA_ACTIVATE=C:\ProgramData\anaconda3\Scripts\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "C:\ProgramData\anaconda3\condabin\conda.bat" (
    set "CONDA_ACTIVATE=C:\ProgramData\anaconda3\condabin\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "C:\ProgramData\miniconda3\Scripts\conda.bat" (
    set "CONDA_ACTIVATE=C:\ProgramData\miniconda3\Scripts\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "C:\ProgramData\miniconda3\condabin\conda.bat" (
    set "CONDA_ACTIVATE=C:\ProgramData\miniconda3\condabin\conda.bat"
    set "CONDA_ACTIVATE_MODE=conda"
) else if exist "%USERPROFILE%\anaconda3\Scripts\activate.bat" (
    set "CONDA_ACTIVATE=%USERPROFILE%\anaconda3\Scripts\activate.bat"
    set "CONDA_ACTIVATE_MODE=activate"
) else if exist "%USERPROFILE%\miniconda3\Scripts\activate.bat" (
    set "CONDA_ACTIVATE=%USERPROFILE%\miniconda3\Scripts\activate.bat"
    set "CONDA_ACTIVATE_MODE=activate"
) else if exist "D:\anaconda3\Scripts\activate.bat" (
    set "CONDA_ACTIVATE=D:\anaconda3\Scripts\activate.bat"
    set "CONDA_ACTIVATE_MODE=activate"
) else if exist "C:\ProgramData\anaconda3\Scripts\activate.bat" (
    set "CONDA_ACTIVATE=C:\ProgramData\anaconda3\Scripts\activate.bat"
    set "CONDA_ACTIVATE_MODE=activate"
) else if exist "C:\ProgramData\miniconda3\Scripts\activate.bat" (
    set "CONDA_ACTIVATE=C:\ProgramData\miniconda3\Scripts\activate.bat"
    set "CONDA_ACTIVATE_MODE=activate"
)

if "%CONDA_ACTIVATE%"=="" (
    echo ERROR: Neither conda.bat nor activate.bat was found.
    echo Please check your Anaconda/Miniconda installation path.
    echo.
    pause
    exit /b 1
)

echo Using conda activation script:
echo %CONDA_ACTIVATE%
echo.
echo Activating conda environment: %CONDA_ENV%
echo.

if "%CONDA_ACTIVATE_MODE%"=="conda" (
    call "%CONDA_ACTIVATE%" activate "%CONDA_ENV%"
) else (
    call "%CONDA_ACTIVATE%" "%CONDA_ENV%"
)

if errorlevel 1 (
    echo ERROR: Failed to activate conda environment: %CONDA_ENV%
    echo Please check whether the environment name is correct.
    echo.
    pause
    exit /b 1
)

echo Using Python:
"%CONDA_PREFIX%\python.exe" -c "import sys; print(sys.executable)"
echo.

rem ================================
rem Andor CCD Agent defaults
rem ================================
rem Agent host defaults to all network interfaces so the VIGAS backend can connect from another PC.
rem Agent port defaults to 20013. Override by setting ANDOR_AGENT_PORT before running this script.
if "%ANDOR_AGENT_HOST%"=="" set "ANDOR_AGENT_HOST=0.0.0.0"
if "%ANDOR_AGENT_PORT%"=="" set "ANDOR_AGENT_PORT=20013"

rem Initialize the SDK camera and request cooler-on as soon as this agent starts.
rem Acquisition still starts only after VIGAS sends Start Live.
if "%ANDOR_AGENT_CONNECT_ON_STARTUP%"=="" set "ANDOR_AGENT_CONNECT_ON_STARTUP=1"
if "%ANDOR_AGENT_COOLER_ON_STARTUP%"=="" set "ANDOR_AGENT_COOLER_ON_STARTUP=1"

rem Cooler is not turned off on disconnect or heartbeat timeout.
rem Set to 1 only if closing the agent should also turn the cooler off.
if "%ANDOR_AGENT_COOLER_OFF_ON_EXIT%"=="" set "ANDOR_AGENT_COOLER_OFF_ON_EXIT=0"

rem ================================
rem Andor SDK2 / real-camera backend
rem ================================
rem CCD.py on the shield-room camera computer uses pylablib with:
rem     pll.par["devices/dlls/andor_sdk2"] = "C:\Program Files\Andor SOLIS"
rem The agent now uses the same pylablib backend by default.
rem
rem You can override the SDK2 path by either:
rem   1) setting ANDOR_SDK2_PATH before running this script, or
rem   2) passing the path as the first argument, for example:
rem      run_windows.bat "C:\Program Files\Andor SOLIS"
if not "%~1"=="" set "ANDOR_SDK2_PATH=%~1"
if "%ANDOR_CAMERA_BACKEND%"=="" set "ANDOR_CAMERA_BACKEND=pylablib"
if "%ANDOR_SDK2_PATH%"=="" set "ANDOR_SDK2_PATH=C:\Program Files\Andor SOLIS"
if "%ANDOR_DRIVER_DIR%"=="" set "ANDOR_DRIVER_DIR=%ANDOR_SDK2_PATH%"

rem Add the SDK2/SOLIS folder to PATH as well, so dependent DLLs can be found.
if exist "%ANDOR_SDK2_PATH%" set "PATH=%ANDOR_SDK2_PATH%;%PATH%"

rem Legacy ctypes backend example, only if you deliberately switch back:
rem set "ANDOR_CAMERA_BACKEND=ctypes"
rem set "ANDOR_SDK2_LIBRARY=C:\Program Files\Andor SOLIS\atmcd64d.dll"

rem Optional simulation mode for protocol testing without camera hardware.
rem Leave this commented on the real EMCCD computer.
rem set "ANDOR_SIMULATE=1"

echo Andor Agent host: %ANDOR_AGENT_HOST%
echo Andor Agent port: %ANDOR_AGENT_PORT%
echo Camera backend: %ANDOR_CAMERA_BACKEND%
echo Andor SDK2 path: %ANDOR_SDK2_PATH%
echo Andor driver dir: %ANDOR_DRIVER_DIR%
echo Connect camera on startup: %ANDOR_AGENT_CONNECT_ON_STARTUP%
echo Cooler on at startup: %ANDOR_AGENT_COOLER_ON_STARTUP%
echo Cooler off on agent exit: %ANDOR_AGENT_COOLER_OFF_ON_EXIT%
if "%ANDOR_SIMULATE%"=="" (
    echo Andor simulation mode: 0
) else (
    echo Andor simulation mode: %ANDOR_SIMULATE%
)
echo.

"%CONDA_PREFIX%\python.exe" app.py --host "%ANDOR_AGENT_HOST%" --port "%ANDOR_AGENT_PORT%"

echo.
echo Andor CCD Agent has stopped.
pause
