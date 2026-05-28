@echo off
setlocal

rem Always switch to the directory where this .bat file is located.
rem This makes the script work even when it is started from a Desktop shortcut.
cd /d "%~dp0"

echo Starting VIGAS Web Dashboard server...
echo Project directory: %CD%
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


rem ================================
rem Numeric worker defaults
rem ================================
rem Fit range scan uses Python process workers. Keep BLAS/OpenMP
rem libraries single-threaded inside each worker to avoid over-subscription.
if "%OMP_NUM_THREADS%"=="" set "OMP_NUM_THREADS=1"
if "%MKL_NUM_THREADS%"=="" set "MKL_NUM_THREADS=1"
if "%OPENBLAS_NUM_THREADS%"=="" set "OPENBLAS_NUM_THREADS=1"
if "%NUMEXPR_NUM_THREADS%"=="" set "NUMEXPR_NUM_THREADS=1"

echo Using Python:
"%CONDA_PREFIX%\python.exe" -c "import sys; print(sys.executable)"
echo.

rem ================================
rem VIGAS backend service defaults
rem ================================
rem VIGAS HTTP backend listens on all network interfaces and port 20011 by default.
if "%VIGAS_SERVER_HOST%"=="" set "VIGAS_SERVER_HOST=0.0.0.0"
if "%VIGAS_SERVER_PORT%"=="" set "VIGAS_SERVER_PORT=20011"

rem ================================
rem CCD port defaults
rem ================================
rem FakeCamera / VIGAS CCD WebSocket stream listens on 20012 by default.
rem External CCD Agent, including Andor iXon 885 Agent, listens on 20013 by default.
if "%VIGAS_CCD_WS_PORT%"=="" set "VIGAS_CCD_WS_PORT=20012"
if "%VIGAS_CCD_AGENT_PORT%"=="" set "VIGAS_CCD_AGENT_PORT=20013"

echo VIGAS backend host: %VIGAS_SERVER_HOST%
echo VIGAS backend port: %VIGAS_SERVER_PORT%
echo CCD WebSocket port: %VIGAS_CCD_WS_PORT%
echo CCD Agent default port: %VIGAS_CCD_AGENT_PORT%
echo.

"%CONDA_PREFIX%\python.exe" server.py

echo.
echo Server has stopped.
pause