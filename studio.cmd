@echo off
rem Launcher for the studio control commands. Usage:  studio status   |   studio budget show
setlocal
set "ROOT=%~dp0"
set "PYTHONPATH=%ROOT%tools"
"%ROOT%.venv\Scripts\python.exe" -m studio %*
