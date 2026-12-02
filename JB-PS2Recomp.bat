@echo off
setlocal
title JB PS2Recomp
cd /d "%~dp0"

set "APP=%~dp0launcher.py"
set "PYW=%~dp0runtime\python\pythonw.exe"
set "PYC=%~dp0runtime\python\python.exe"

if exist "%PYW%" start "" "%PYW%" "%APP%"
if exist "%PYW%" goto :end

if exist "%PYC%" "%PYC%" "%APP%"
if exist "%PYC%" goto :end

where pythonw >nul 2>nul
if %ERRORLEVEL% neq 0 goto :try_python
start "" pythonw "%APP%"
goto :end

:try_python
where python >nul 2>nul
if %ERRORLEVEL% neq 0 goto :no_python
python "%APP%"
goto :end

:no_python
>&2 echo JB PS2Recomp: no Python runtime found.
>&2 echo Keep runtime\python next to this file, or install Python 3.13 with tcl/tk.
pause

:end
endlocal