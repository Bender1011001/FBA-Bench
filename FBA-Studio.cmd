@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "MODE=--open"
set "FORMAT="
if not "%~3"=="" goto :invalid
if /i "%~2"=="--json" set "FORMAT=--json"
if not "%~2"=="" if not defined FORMAT goto :invalid
if /i "%~1"=="--check" set "MODE=--check"
if /i "%~1"=="--help" goto :help
if not "%~1"=="" if /i not "%~1"=="--check" goto :invalid

where py.exe >nul 2>nul && (
    py -3 -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>nul && goto :py
)
for %%P in (python3.13.exe python3.12.exe python3.11.exe python3.10.exe python3.exe python.exe) do (
    where %%P >nul 2>nul && (
        %%P -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>nul && (
            set "PYTHON_EXE=%%P"
            goto :run
        )
    )
)
echo Studio needs Python 3.10 or newer. Install Python and try again.
exit /b 1
:py
py -3 -S scripts\studio.py %MODE% %FORMAT%
exit /b %ERRORLEVEL%
:run
"%PYTHON_EXE%" -S scripts\studio.py %MODE% %FORMAT%
exit /b %ERRORLEVEL%
:help
echo Double-click FBA-Studio.cmd to run Studio. Press Ctrl+C to stop.
echo Use FBA-Studio.cmd --check [--json] to reproduce the published runs.
exit /b 0
:invalid
echo Use FBA-Studio.cmd --help for options.
exit /b 2
